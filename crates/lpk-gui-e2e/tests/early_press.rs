//! A button pressed before the page has its listeners is not lost. The window is on screen before Rust has answered
//! `startup`; the test holds that answer back (`LPK_GUI_WEBDRIVER_HOLD_STARTUP`), presses Enter on the gear and then
//! Ctrl+N, and lets it go: the New archive dialog opens, and only that one (the page holds the last press).
//! Ignored unless the crate was built with `LPK_GUI_E2E=1` (build.rs); CI's `gui-e2e` job sets it.
#![cfg(windows)]
#![forbid(unsafe_code)]

mod common;

use std::path::Path;
use std::time::{Duration, Instant};

use common::{connect_early, page_state, start_driver_with, ROWS_WITHIN};
use fantoccini::{Client, Locator};

/// The Edge WebDriver's port for this test (the others use 4444 to 4453).
const DRIVER_PORT: u16 = 4454;

const ENTER: &str = "\u{E007}";
const CONTROL: &str = "\u{E009}";

const SETTINGS: &str = "#settings[open]";
const NEW_ARCHIVE: &str = "dialog.create[open]";

#[test]
#[cfg_attr(
    not(lpk_gui_e2e),
    ignore = "needs the Edge WebDriver; build with LPK_GUI_E2E=1 (CI's gui-e2e job)"
)]
fn a_press_before_the_page_is_ready_is_kept() {
    let temp = tempfile::tempdir().expect("scratch dir");
    let work = temp.path().to_path_buf();
    let go = work.join("go");
    let mut driver = start_driver_with(
        &work,
        DRIVER_PORT,
        &[("LPK_GUI_WEBDRIVER_HOLD_STARTUP", &go)],
    );
    let rt = tokio::runtime::Builder::new_current_thread()
        .enable_all()
        .build()
        .expect("tokio runtime");
    rt.block_on(async {
        let c = connect_early(&mut driver, &work, vec![], DRIVER_PORT).await;
        let outcome = run(&c, &go).await;
        // The answer always goes out, so that the GUI can end.
        let _ = std::fs::write(&go, b"");
        let _ = c.close().await;
        if let Err(e) = outcome {
            panic!("{e}");
        }
    });
}

async fn there(c: &Client, css: &str) -> bool {
    c.find(Locator::Css(css)).await.is_ok()
}

/// Presses `keys` on the gear until the page holds the button `held`. A press before the webview has drawn its first
/// frame never reaches the page (Chromium drops it), so one press is not enough on any machine.
async fn press_until_held(c: &Client, keys: &str, held: &str) -> Result<(), String> {
    let deadline = Instant::now() + ROWS_WITHIN;
    let css = format!("html[data-lpk-held=\"{held}\"]");
    loop {
        // The gear's tooltip comes with the listeners (`applyStrings`): with it, the page waits no more.
        if there(c, "#settings-open[title]").await {
            return Err(format!(
                "the page was ready before {held} was held: `startup` was not held back"
            ));
        }
        if let Ok(gear) = c.find(Locator::Css("#settings-open")).await {
            gear.send_keys(keys)
                .await
                .map_err(|e| format!("a press for {held}: {e}"))?;
        }
        if there(c, &css).await {
            return Ok(());
        }
        if Instant::now() >= deadline {
            return Err(format!(
                "no press for {held} was held; page: {}",
                page_state(c).await
            ));
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
}

async fn run(c: &Client, go: &Path) -> Result<(), String> {
    press_until_held(c, ENTER, "settings-open").await?;
    press_until_held(c, &format!("{CONTROL}n"), "action-new").await?;
    if there(c, "dialog[open]").await || there(c, "#settings-open[title]").await {
        return Err("the page answered while `startup` was held".into());
    }
    std::fs::write(go, b"").map_err(|e| format!("{}: {e}", go.display()))?;
    let deadline = Instant::now() + ROWS_WITHIN;
    while !there(c, NEW_ARCHIVE).await {
        if Instant::now() >= deadline {
            return Err(format!(
                "the held Ctrl+N opened no dialog; page: {}",
                page_state(c).await
            ));
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    if there(c, SETTINGS).await {
        return Err("both presses were answered, not the last one only".into());
    }
    Ok(())
}
