//! The GUI's cargo-deny policy (`crates/lpk-gui/deny.toml`, run with `cargo deny --manifest-path
//! crates/lpk-gui/Cargo.toml check`) is the main policy (`deny.toml`) for the GUI's triples: the
//! duplicated tables must stay equal.
#![allow(clippy::unwrap_used)]

use std::path::Path;

fn load(p: &Path) -> toml::Table {
    std::fs::read_to_string(p).unwrap().parse().unwrap()
}

#[test]
fn the_gui_deny_policy_duplicates_the_main_one() {
    let dir = Path::new(env!("CARGO_MANIFEST_DIR"));
    let main = load(&dir.join("../../deny.toml"));
    let gui = load(&dir.join("deny.toml"));
    for table in ["advisories", "licenses", "bans", "sources"] {
        assert_eq!(main.get(table), gui.get(table), "[{table}] differs");
    }
    // The intended differences, all in [graph]: the main check excludes lpk-gui; the GUI's
    // check limits the graph to the Windows triples it ships on.
    let mg = main["graph"].as_table().unwrap();
    let gg = gui["graph"].as_table().unwrap();
    assert_eq!(mg.get("all-features"), gg.get("all-features"));
    assert_eq!(
        mg["exclude"].as_array().unwrap(),
        &[toml::Value::from("lpk-gui")]
    );
    let targets: Vec<&str> = gg["targets"]
        .as_array()
        .unwrap()
        .iter()
        .map(|v| v.as_str().unwrap())
        .collect();
    assert_eq!(
        targets,
        ["x86_64-pc-windows-msvc", "aarch64-pc-windows-msvc"]
    );
    let keys = |t: &toml::Table| t.keys().cloned().collect::<Vec<_>>();
    assert_eq!(keys(mg), ["all-features", "exclude"]);
    assert_eq!(keys(gg), ["all-features", "targets"]);
    // No other top-level table on either side.
    assert_eq!(keys(&main), keys(&gui));
}

/// The ids in `[advisories] ignore` are crate-wide (cargo-deny has no per-version allow), so the
/// RUSTSEC-2026-0594 ignore must not hide a vulnerable `cookie`: the only version the ignore is
/// meant for is 0.16.2 (a dev-only `webdriver`, `private` feature off); every other one must be
/// patched (>= 0.18.3).
fn vulnerable_cookies(lock_text: &str) -> Vec<String> {
    let lock: toml::Table = lock_text.parse().unwrap();
    let mut bad = Vec::new();
    for p in lock["package"].as_array().unwrap() {
        if p["name"].as_str() != Some("cookie") {
            continue;
        }
        let v = p["version"].as_str().unwrap();
        let nums: Vec<u64> = v.split('.').map(|n| n.parse().unwrap()).collect();
        let ok = v == "0.16.2" || nums >= vec![0, 18, 3];
        if !ok {
            bad.push(v.to_string());
        }
    }
    bad
}

#[test]
fn the_cookie_ignore_hides_only_the_known_dev_only_version() {
    let dir = Path::new(env!("CARGO_MANIFEST_DIR"));
    let lock = std::fs::read_to_string(dir.join("../../Cargo.lock")).unwrap();
    let bad = vulnerable_cookies(&lock);
    assert!(
        bad.is_empty(),
        "cookie {bad:?} in Cargo.lock: the RUSTSEC-2026-0594 ignore in deny.toml would hide a vulnerable cookie (only 0.16.2 or >= 0.18.3 may appear)"
    );
}

#[test]
fn the_cookie_check_catches_a_vulnerable_version() {
    let lock = "[[package]]\nname = \"cookie\"\nversion = \"0.18.2\"\n\n[[package]]\nname = \"cookie\"\nversion = \"0.16.2\"\n\n[[package]]\nname = \"cookie\"\nversion = \"0.18.3\"\n";
    assert_eq!(vulnerable_cookies(lock), ["0.18.2"]);
}
