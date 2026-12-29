//! Native helpers for RWebly, a lightweight CDP browser automation library.
//!
//! The Rust layer performs fast, portable discovery of Chrome/Chromium/Edge/
//! Brave executables (including Playwright's browser cache) and parses
//! Chrome's `DevToolsActivePort` handshake file.  The asynchronous WebSocket
//! CDP transport lives in the Python package so commands, events and futures
//! share one asyncio event loop without extra threads.

use std::collections::HashSet;
use std::env;
use std::fs;
use std::path::{Path, PathBuf};

use pyo3::prelude::*;
use pyo3::types::PyModule;

/// Normalize a browser channel alias to the canonical executable family name.
fn normalize_channel(channel: &str) -> Option<&'static str> {
    match channel.trim().to_ascii_lowercase().as_str() {
        "chrome" | "google-chrome" | "google-chrome-stable" | "chrome-stable" => Some("chrome"),
        "chromium" | "chromium-browser" => Some("chromium"),
        "msedge" | "edge" | "microsoft-edge" | "microsoft-edge-stable" => Some("msedge"),
        "brave" | "brave-browser" => Some("brave"),
        "chrome-headless-shell" | "headless-shell" | "chromium-headless-shell" => {
            Some("chrome-headless-shell")
        }
        _ => None,
    }
}

/// Infer a browser family name from an executable file name.
fn infer_name(path: &Path) -> &'static str {
    let stem = path
        .file_stem()
        .and_then(|value| value.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();
    match stem.as_str() {
        "chrome" | "google-chrome" | "google-chrome-stable" => "chrome",
        "chromium" | "chromium-browser" => "chromium",
        "msedge" | "microsoft-edge" | "microsoft-edge-stable" => "msedge",
        "brave" | "brave-browser" => "brave",
        "chrome-headless-shell" => "chrome-headless-shell",
        _ => "custom",
    }
}

/// Parse the two-line `DevToolsActivePort` file written by Chromium.
fn parse_active_port(contents: &str) -> Option<(u16, String)> {
    let mut lines = contents
        .lines()
        .map(str::trim)
        .filter(|line| !line.is_empty());
    let port: u16 = lines.next()?.parse().ok()?;
    if port == 0 {
        return None;
    }
    let ws_path = lines.next()?;
    if !ws_path.starts_with('/') {
        return None;
    }
    Some((port, ws_path.to_string()))
}

fn push_candidate(
    out: &mut Vec<(String, String, String)>,
    seen: &mut HashSet<String>,
    name: &str,
    path: PathBuf,
    source: &str,
) {
    if !path.is_file() {
        return;
    }
    let key = {
        let text = path.to_string_lossy();
        if cfg!(windows) {
            text.to_ascii_lowercase()
        } else {
            text.into_owned()
        }
    };
    if seen.insert(key) {
        out.push((
            name.to_string(),
            path.to_string_lossy().into_owned(),
            source.to_string(),
        ));
    }
}

fn add_if_file(
    out: &mut Vec<(String, String, String)>,
    seen: &mut HashSet<String>,
    name: &str,
    path: PathBuf,
    source: &str,
) {
    push_candidate(out, seen, name, path, source);
}

fn env_path(name: &str) -> Option<PathBuf> {
    env::var_os(name).map(PathBuf::from)
}

fn home_dir() -> Option<PathBuf> {
    env_path("HOME").or_else(|| env_path("USERPROFILE"))
}

fn standard_candidates() -> Vec<(&'static str, PathBuf)> {
    let mut items: Vec<(&'static str, PathBuf)> = Vec::new();
    if cfg!(target_os = "windows") {
        let roots = [
            env_path("PROGRAMFILES"),
            env_path("PROGRAMFILES(X86)"),
            env_path("PROGRAMW6432"),
        ];
        for root in roots.iter().flatten() {
            items.push((
                "chrome",
                root.join("Google")
                    .join("Chrome")
                    .join("Application")
                    .join("chrome.exe"),
            ));
            items.push((
                "chromium",
                root.join("Chromium").join("Application").join("chrome.exe"),
            ));
            items.push((
                "msedge",
                root.join("Microsoft")
                    .join("Edge")
                    .join("Application")
                    .join("msedge.exe"),
            ));
            items.push((
                "brave",
                root.join("BraveSoftware")
                    .join("Brave-Browser")
                    .join("Application")
                    .join("brave.exe"),
            ));
        }
        if let Some(local) = env_path("LOCALAPPDATA") {
            items.push((
                "chrome",
                local
                    .join("Google")
                    .join("Chrome")
                    .join("Application")
                    .join("chrome.exe"),
            ));
            items.push((
                "chromium",
                local
                    .join("Chromium")
                    .join("Application")
                    .join("chrome.exe"),
            ));
            items.push((
                "msedge",
                local
                    .join("Microsoft")
                    .join("Edge")
                    .join("Application")
                    .join("msedge.exe"),
            ));
            items.push((
                "brave",
                local
                    .join("BraveSoftware")
                    .join("Brave-Browser")
                    .join("Application")
                    .join("brave.exe"),
            ));
        }
    } else if cfg!(target_os = "macos") {
        let app_roots: Vec<PathBuf> = {
            let mut roots = vec![PathBuf::from("/Applications")];
            if let Some(home) = home_dir() {
                roots.push(home.join("Applications"));
            }
            roots
        };
        for root in &app_roots {
            items.push((
                "chrome",
                root.join("Google Chrome.app")
                    .join("Contents")
                    .join("MacOS")
                    .join("Google Chrome"),
            ));
            items.push((
                "chromium",
                root.join("Chromium.app")
                    .join("Contents")
                    .join("MacOS")
                    .join("Chromium"),
            ));
            items.push((
                "msedge",
                root.join("Microsoft Edge.app")
                    .join("Contents")
                    .join("MacOS")
                    .join("Microsoft Edge"),
            ));
            items.push((
                "brave",
                root.join("Brave Browser.app")
                    .join("Contents")
                    .join("MacOS")
                    .join("Brave Browser"),
            ));
        }
    } else {
        let fixed = [
            ("chrome", "/usr/bin/google-chrome"),
            ("chrome", "/usr/bin/google-chrome-stable"),
            ("chrome", "/opt/google/chrome/chrome"),
            ("chromium", "/usr/bin/chromium"),
            ("chromium", "/usr/bin/chromium-browser"),
            ("chromium", "/snap/bin/chromium"),
            ("msedge", "/usr/bin/microsoft-edge"),
            ("msedge", "/usr/bin/microsoft-edge-stable"),
            ("msedge", "/opt/microsoft/msedge/msedge"),
            ("brave", "/usr/bin/brave-browser"),
            ("brave", "/usr/bin/brave-browser-stable"),
        ];
        for (name, path) in fixed {
            items.push((name, PathBuf::from(path)));
        }
        if let Some(path_var) = env::var_os("PATH") {
            let names = [
                ("chrome", "google-chrome"),
                ("chrome", "google-chrome-stable"),
                ("chromium", "chromium"),
                ("chromium", "chromium-browser"),
                ("msedge", "microsoft-edge"),
                ("msedge", "microsoft-edge-stable"),
                ("brave", "brave-browser"),
            ];
            for dir in env::split_paths(&path_var) {
                for (name, exe) in names {
                    items.push((name, dir.join(exe)));
                }
            }
        }
    }
    items
}

fn playwright_cache_roots() -> Vec<PathBuf> {
    if let Some(value) = env::var_os("PLAYWRIGHT_BROWSERS_PATH") {
        let text = value.to_string_lossy();
        if !text.is_empty() && text != "0" {
            return vec![PathBuf::from(value)];
        }
    }
    if cfg!(target_os = "windows") {
        env_path("LOCALAPPDATA")
            .map(|base| vec![base.join("ms-playwright")])
            .unwrap_or_default()
    } else if cfg!(target_os = "macos") {
        home_dir()
            .map(|home| vec![home.join("Library").join("Caches").join("ms-playwright")])
            .unwrap_or_default()
    } else {
        let base =
            env_path("XDG_CACHE_HOME").or_else(|| home_dir().map(|home| home.join(".cache")));
        base.map(|base| vec![base.join("ms-playwright")])
            .unwrap_or_default()
    }
}

fn version_key(name: &str, prefix: &str) -> Vec<u32> {
    name.trim_start_matches(prefix)
        .split('.')
        .filter_map(|part| part.parse::<u32>().ok())
        .collect()
}

fn chromium_cache_executable(dir: &Path) -> Option<PathBuf> {
    let candidates: Vec<PathBuf> = if cfg!(target_os = "windows") {
        vec![
            dir.join("chrome-win64").join("chrome.exe"),
            dir.join("chrome-win").join("chrome.exe"),
        ]
    } else if cfg!(target_os = "macos") {
        vec![
            dir.join("chrome-mac-arm64")
                .join("Google Chrome for Testing.app")
                .join("Contents")
                .join("MacOS")
                .join("Google Chrome for Testing"),
            dir.join("chrome-mac-x64")
                .join("Google Chrome for Testing.app")
                .join("Contents")
                .join("MacOS")
                .join("Google Chrome for Testing"),
            dir.join("chrome-mac")
                .join("Chromium.app")
                .join("Contents")
                .join("MacOS")
                .join("Chromium"),
            dir.join("chrome-mac")
                .join("Google Chrome for Testing.app")
                .join("Contents")
                .join("MacOS")
                .join("Google Chrome for Testing"),
            dir.join("chrome-mac-arm64")
                .join("Chromium.app")
                .join("Contents")
                .join("MacOS")
                .join("Chromium"),
        ]
    } else {
        vec![
            dir.join("chrome-linux64").join("chrome"),
            dir.join("chrome-linux").join("chrome"),
        ]
    };
    candidates.into_iter().find(|path| path.is_file())
}

fn headless_shell_cache_executable(dir: &Path) -> Option<PathBuf> {
    let candidates: Vec<PathBuf> = if cfg!(target_os = "windows") {
        vec![
            dir.join("chrome-headless-shell-win64")
                .join("chrome-headless-shell.exe"),
            dir.join("chrome-headless-shell-win")
                .join("chrome-headless-shell.exe"),
        ]
    } else if cfg!(target_os = "macos") {
        vec![
            dir.join("chrome-headless-shell-mac-arm64")
                .join("chrome-headless-shell"),
            dir.join("chrome-headless-shell-mac-x64")
                .join("chrome-headless-shell"),
            dir.join("chrome-headless-shell-mac")
                .join("chrome-headless-shell"),
        ]
    } else {
        vec![
            dir.join("chrome-headless-shell-linux64")
                .join("chrome-headless-shell"),
            dir.join("chrome-headless-shell-linux")
                .join("chrome-headless-shell"),
        ]
    };
    candidates.into_iter().find(|path| path.is_file())
}

fn add_playwright_cache(
    out: &mut Vec<(String, String, String)>,
    seen: &mut HashSet<String>,
    include_headless_shell: bool,
) {
    for root in playwright_cache_roots() {
        let Ok(entries) = fs::read_dir(&root) else {
            continue;
        };
        let mut full_dirs: Vec<(Vec<u32>, PathBuf)> = Vec::new();
        let mut shell_dirs: Vec<(Vec<u32>, PathBuf)> = Vec::new();
        for entry in entries.flatten() {
            let path = entry.path();
            if !path.is_dir() {
                continue;
            }
            let Some(name) = path.file_name().and_then(|value| value.to_str()) else {
                continue;
            };
            if name.starts_with("chromium_headless_shell-") {
                shell_dirs.push((version_key(name, "chromium_headless_shell-"), path));
            } else if name.starts_with("chromium-") {
                full_dirs.push((version_key(name, "chromium-"), path));
            }
        }
        full_dirs.sort_by(|a, b| b.0.cmp(&a.0).then_with(|| b.1.cmp(&a.1)));
        shell_dirs.sort_by(|a, b| b.0.cmp(&a.0).then_with(|| b.1.cmp(&a.1)));
        for (_, dir) in full_dirs {
            if let Some(exe) = chromium_cache_executable(&dir) {
                add_if_file(out, seen, "chromium", exe, "playwright-cache");
            }
        }
        if include_headless_shell {
            for (_, dir) in shell_dirs {
                if let Some(exe) = headless_shell_cache_executable(&dir) {
                    add_if_file(out, seen, "chrome-headless-shell", exe, "playwright-cache");
                }
            }
        }
    }
}

/// Discover installed Chromium-based browsers in priority order.
///
/// Returns tuples of `(family_name, executable_path, source)` where source is
/// `"standard"`, `"playwright-cache"` or `"extra"`.  Duplicate paths are
/// removed.  Families: `chrome`, `chromium`, `msedge`, `brave`,
/// `chrome-headless-shell` and `custom`.
#[pyfunction]
#[pyo3(signature = (extra_paths=None, include_playwright_cache=true, include_headless_shell=false))]
fn discover_browsers(
    extra_paths: Option<Vec<String>>,
    include_playwright_cache: bool,
    include_headless_shell: bool,
) -> Vec<(String, String, String)> {
    let mut out: Vec<(String, String, String)> = Vec::new();
    let mut seen: HashSet<String> = HashSet::new();

    for (name, path) in standard_candidates() {
        add_if_file(&mut out, &mut seen, name, path, "standard");
    }
    if include_playwright_cache {
        add_playwright_cache(&mut out, &mut seen, include_headless_shell);
    }
    if let Some(extras) = extra_paths {
        for raw in extras {
            let path = PathBuf::from(&raw);
            let name = infer_name(&path);
            push_candidate(&mut out, &mut seen, name, path, "extra");
        }
    }
    out
}

/// Return the first browser matching `channel` (or any browser when omitted).
///
/// Returns `(family_name, executable_path, source)` or `None`.
#[pyfunction]
#[pyo3(signature = (channel=None, extra_paths=None, include_playwright_cache=true, include_headless_shell=false))]
fn find_browser(
    channel: Option<&str>,
    extra_paths: Option<Vec<String>>,
    include_playwright_cache: bool,
    include_headless_shell: bool,
) -> Option<(String, String, String)> {
    let wanted = channel.and_then(normalize_channel);
    let want_shell = wanted == Some("chrome-headless-shell");
    let candidates = discover_browsers(
        extra_paths,
        include_playwright_cache,
        include_headless_shell || want_shell,
    );
    match wanted {
        Some(name) => candidates.into_iter().find(|item| item.0 == name),
        None => candidates.into_iter().next(),
    }
}

/// Read `<profile_dir>/DevToolsActivePort` and return `(port, ws_path)`.
///
/// Returns `None` while the file is absent, incomplete or invalid, so callers
/// can poll until Chromium finishes starting.
#[pyfunction]
fn read_devtools_active_port(profile_dir: &str) -> Option<(u16, String)> {
    let path = Path::new(profile_dir).join("DevToolsActivePort");
    let contents = fs::read_to_string(path).ok()?;
    parse_active_port(&contents)
}

/// Return the crate version string.
#[pyfunction]
fn engine_version() -> &'static str {
    env!("CARGO_PKG_VERSION")
}

/// Canonicalize a browser channel alias, exposed for Python-side validation.
#[pyfunction]
fn normalize_browser_channel(channel: &str) -> Option<String> {
    normalize_channel(channel).map(str::to_string)
}

#[pymodule]
fn _core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add("__version__", env!("CARGO_PKG_VERSION"))?;
    m.add_function(wrap_pyfunction!(engine_version, m)?)?;
    m.add_function(wrap_pyfunction!(discover_browsers, m)?)?;
    m.add_function(wrap_pyfunction!(find_browser, m)?)?;
    m.add_function(wrap_pyfunction!(read_devtools_active_port, m)?)?;
    m.add_function(wrap_pyfunction!(normalize_browser_channel, m)?)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_active_port_file() {
        assert_eq!(
            parse_active_port("9222\n/devtools/browser/abc-123\n"),
            Some((9222, "/devtools/browser/abc-123".to_string()))
        );
        assert_eq!(
            parse_active_port(" 50000 \r\n/devtools/browser/x\r\n"),
            Some((50000, "/devtools/browser/x".to_string()))
        );
        assert_eq!(parse_active_port("0\n/devtools/browser/x"), None);
        assert_eq!(parse_active_port("9222\n"), None);
        assert_eq!(parse_active_port("nope\n/devtools/browser/x"), None);
        assert_eq!(parse_active_port("9222\ndevtools/browser/x"), None);
    }

    #[test]
    fn normalizes_channel_aliases() {
        assert_eq!(normalize_channel("Google-Chrome"), Some("chrome"));
        assert_eq!(normalize_channel("msedge"), Some("msedge"));
        assert_eq!(normalize_channel("EDGE"), Some("msedge"));
        assert_eq!(normalize_channel("brave-browser"), Some("brave"));
        assert_eq!(
            normalize_channel("headless-shell"),
            Some("chrome-headless-shell")
        );
        assert_eq!(normalize_channel("firefox"), None);
    }

    #[test]
    fn infers_browser_names() {
        assert_eq!(infer_name(Path::new("/tmp/chrome.exe")), "chrome");
        assert_eq!(infer_name(Path::new("/tmp/msedge.exe")), "msedge");
        assert_eq!(infer_name(Path::new("/tmp/brave")), "brave");
        assert_eq!(infer_name(Path::new("/tmp/unknown-browser")), "custom");
    }

    #[test]
    fn deduplicates_candidates() {
        let mut out = Vec::new();
        let mut seen = HashSet::new();
        let exe = env::current_exe().expect("current exe");
        push_candidate(&mut out, &mut seen, "custom", exe.clone(), "extra");
        push_candidate(&mut out, &mut seen, "custom", exe, "extra");
        assert_eq!(out.len(), 1);
    }
}
