//! The help links (E9-5): each dialog of the GUI has a page of the user guide, and the dialog's
//! help button (or F1) opens it in the default browser.
//!
//! - The list of dialogs lives here, once: [`HelpPage::ALL`]. The frontend names a page by its
//!   serialised name (`data-help="create"` in `index.html`, `dataset.help = "create"` in the
//!   wizards' scripts) and the tests below read both sides, so a dialog without a page, a page
//!   without a dialog and a link that reaches nothing all fail a test.
//! - What counts as a dialog: the main window (the archive browser, with its preview pane, its
//!   recents and its command bar) and every `<dialog>` element the page has or builds: Settings,
//!   About, the create wizard, the extract wizard and the maintenance wizard, which shows four
//!   different dialogs (Test, Check and repair, History, Update from folder). The password
//!   prompt is Rust's own native window, not part of the page; its pages say so.
//! - The page never holds an address: it sends `{"help": "<name>"}` through the About box's
//!   `about_open` command (as [`crate::about::Link::Help`]), and the address is built here.

use serde::{Deserialize, Serialize};

/// A dialog of the GUI, and so a page of the user guide.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum HelpPage {
    /// The main window: the archive browser, the preview and the command bar.
    Browser,
    /// The "New archive" wizard.
    Create,
    /// The extract wizard.
    Extract,
    /// The Test dialog.
    Test,
    /// The "Check and repair" dialogs.
    Check,
    /// The History dialog (browse and roll back).
    History,
    /// The "Update from folder" dialog.
    Update,
    /// The Settings dialog.
    Settings,
    /// The About box.
    About,
}

impl HelpPage {
    /// Every dialog, in the order of the guide.
    pub const ALL: [HelpPage; 9] = [
        HelpPage::Browser,
        HelpPage::Create,
        HelpPage::Extract,
        HelpPage::Test,
        HelpPage::Check,
        HelpPage::History,
        HelpPage::Update,
        HelpPage::Settings,
        HelpPage::About,
    ];

    /// The name the page sends: the serialised name, and the guide page's file stem.
    pub fn name(self) -> &'static str {
        match self {
            HelpPage::Browser => "browser",
            HelpPage::Create => "create",
            HelpPage::Extract => "extract",
            HelpPage::Test => "test",
            HelpPage::Check => "check",
            HelpPage::History => "history",
            HelpPage::Update => "update",
            HelpPage::Settings => "settings",
            HelpPage::About => "about",
        }
    }

    /// The fixed address the help control opens.
    pub fn url(self) -> &'static str {
        match self {
            HelpPage::Browser => "https://charon89.github.io/litepack/guide/browser.html",
            HelpPage::Create => "https://charon89.github.io/litepack/guide/create.html",
            HelpPage::Extract => "https://charon89.github.io/litepack/guide/extract.html",
            HelpPage::Test => "https://charon89.github.io/litepack/guide/test.html",
            HelpPage::Check => "https://charon89.github.io/litepack/guide/check.html",
            HelpPage::History => "https://charon89.github.io/litepack/guide/history.html",
            HelpPage::Update => "https://charon89.github.io/litepack/guide/update.html",
            HelpPage::Settings => "https://charon89.github.io/litepack/guide/settings.html",
            HelpPage::About => "https://charon89.github.io/litepack/guide/about.html",
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::BTreeSet;
    use std::path::{Path, PathBuf};

    /// The user guide's folder in the documentation site.
    const GUIDE_URL: &str = "https://charon89.github.io/litepack/guide/";

    /// The page's source file under `book/src`.
    fn source(p: HelpPage) -> String {
        format!("guide/{}.md", p.name())
    }

    fn root() -> PathBuf {
        Path::new(env!("CARGO_MANIFEST_DIR")).join("../..")
    }

    fn read(path: &Path) -> String {
        std::fs::read_to_string(path).unwrap_or_else(|e| panic!("{}: {e}", path.display()))
    }

    #[test]
    fn the_list_names_every_page_once() {
        let names: BTreeSet<_> = HelpPage::ALL.iter().map(|p| p.name()).collect();
        assert_eq!(names.len(), HelpPage::ALL.len());
        // The serialised name is the name (the page sends it).
        for p in HelpPage::ALL {
            assert_eq!(
                serde_json::to_string(&p).unwrap(),
                format!("\"{}\"", p.name())
            );
            let back: HelpPage = serde_json::from_str(&format!("\"{}\"", p.name())).unwrap();
            assert_eq!(back, p);
        }
        assert!(serde_json::from_str::<HelpPage>("\"https://example.org/\"").is_err());
    }

    #[test]
    fn every_dialog_has_a_guide_page_in_the_book() {
        let book = root().join("book/src");
        let summary = read(&book.join("SUMMARY.md"));
        for p in HelpPage::ALL {
            assert_eq!(
                p.url(),
                format!("{GUIDE_URL}{}.html", p.name()),
                "{}",
                p.name()
            );
            let src = source(p);
            assert!(book.join(&src).is_file(), "{}: {src} is missing", p.name());
            assert!(
                summary.contains(&format!("({src})")),
                "{}: {src} is not in SUMMARY.md",
                p.name()
            );
        }
    }

    #[test]
    fn a_help_link_is_a_link_the_page_can_send() {
        let link = crate::about::Link::Help(HelpPage::Create);
        assert_eq!(link.url(), HelpPage::Create.url());
        assert_eq!(
            serde_json::to_string(&link).unwrap(),
            r#"{"help":"create"}"#
        );
        let back: crate::about::Link = serde_json::from_str(r#"{"help":"about"}"#).unwrap();
        assert_eq!(back, crate::about::Link::Help(HelpPage::About));
        // Never an address, never an unknown page.
        assert!(serde_json::from_str::<crate::about::Link>(r#"{"help":"x"}"#).is_err());
        assert!(
            serde_json::from_str::<crate::about::Link>(r#"{"help":"https://example.org/"}"#)
                .is_err()
        );
    }

    /// The page names the frontend uses, from its sources: `data-help="x"` (index.html) and
    /// `dataset.help = "x"` / `helpPage = "x"` (the wizards).
    fn frontend_names() -> BTreeSet<String> {
        let mut found = BTreeSet::new();
        let gui = root().join("apps/gui");
        for entry in std::fs::read_dir(&gui).unwrap() {
            let path = entry.unwrap().path();
            let ext = path.extension().and_then(|e| e.to_str());
            if !matches!(ext, Some("js" | "html")) {
                continue;
            }
            let text = read(&path);
            for marker in ["data-help=\"", "dataset.help = \"", "helpPage = \""] {
                let mut rest = text.as_str();
                while let Some(at) = rest.find(marker) {
                    rest = &rest[at + marker.len()..];
                    if let Some(end) = rest.find('"') {
                        found.insert(rest[..end].to_string());
                    }
                }
            }
        }
        found
    }

    #[test]
    fn the_frontend_names_exactly_the_pages_of_the_list() {
        let listed: BTreeSet<String> = HelpPage::ALL.iter().map(|p| p.name().to_string()).collect();
        assert_eq!(frontend_names(), listed);
    }

    #[test]
    fn every_dialog_the_page_has_or_builds_has_its_help_control() {
        let gui = root().join("apps/gui");
        // Static dialogs: a data-help page and a help button inside each.
        let html = read(&gui.join("index.html"));
        let dialogs: Vec<&str> = html.split("<dialog").skip(1).collect();
        assert!(dialogs.len() >= 2, "settings and about");
        for d in dialogs {
            let (open, rest) = d.split_once('>').unwrap();
            let body = rest.split("</dialog>").next().unwrap();
            assert!(
                open.contains("data-help=\""),
                "a dialog without data-help: {open}"
            );
            assert!(
                body.contains("class=\"help\""),
                "a dialog without a help button: {open}"
            );
        }
        // The help button leads Settings, so its first body control is focused by script (an
        // `autofocus` would land on the help button when the build hides that control).
        assert!(!html.contains("autofocus"), "autofocus in index.html");
        let main = read(&gui.join("main.js"));
        assert!(main
            .contains("tabStops($(\"settings\").querySelector(\".settings-body\"))[0]?.focus()"));
        // A help failure shows in About's own alert.
        assert!(html.contains("id=\"about-alert\" class=\"dialog-error\" role=\"alert\" hidden"));
        // The window itself.
        assert!(html.contains("<body data-help=\"browser\">"));
        assert!(html.contains("id=\"help-open\""));
        // Every script that builds a dialog is one of the covered ones below: a new one fails here.
        let covered = ["extract.js", "create.js", "maintain.js"];
        let mut builders = BTreeSet::new();
        for entry in std::fs::read_dir(&gui).unwrap() {
            let path = entry.unwrap().path();
            if path.extension().and_then(|e| e.to_str()) != Some("js") {
                continue;
            }
            let text = read(&path);
            let builds = [
                "el(\"dialog\"",
                "el('dialog'",
                "createElement(\"dialog\"",
                "createElement('dialog'",
                "createElement(`dialog`",
                "<dialog",
            ]
            .iter()
            .any(|p| text.contains(p));
            if builds {
                builders.insert(path.file_name().unwrap().to_string_lossy().into_owned());
            }
        }
        let covered_set: BTreeSet<String> = covered.iter().map(|s| s.to_string()).collect();
        assert_eq!(
            builders, covered_set,
            "a script builds a dialog that has no help check (or a covered one no longer does)"
        );
        // Built dialogs: every phase's header comes from dialogHead, and the dialog says its page.
        for (file, pages) in [
            ("extract.js", &["extract"][..]),
            ("create.js", &["create"][..]),
            ("maintain.js", &["test", "check", "history", "update"][..]),
        ] {
            let js = read(&gui.join(file));
            assert!(js.contains("dialogHead("), "{file}: no help header");
            assert!(
                !js.contains("el(\"h2\""),
                "{file}: a title built without dialogHead"
            );
            for page in pages {
                assert!(
                    js.contains(&format!("helpPage = \"{page}\""))
                        || js.contains(&format!("dataset.help = \"{page}\"")),
                    "{file}: {page}"
                );
            }
        }
        // The strings the controls use.
        let strings = read(&gui.join("strings/en.json"));
        for key in [
            "help.open",
            "help.settings",
            "help.about",
            "help.dialog",
            "help.tooltip",
            "help.failed",
        ] {
            assert!(strings.contains(&format!("\"{key}\"")), "{key}");
        }
    }
}
