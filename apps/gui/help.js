// The help links (E9-5): every dialog has a help button in its header, and F1 opens the page of
// the dialog that has the focus (the window's page when no dialog is open). The page of a dialog
// is named by `data-help` on it (the window: on <body>); the name goes to Rust through the About
// box's `about_open` command as `{help: name}` - a closed set there, so the page never holds an
// address. The list of names is crates/lpk-gui/src/help.rs's `HelpPage::ALL`, and its tests read
// this folder. Text goes in through textContent and attributes only.

let host = null;

// The string lookup main.js gave (set by wireHelp).
const t = (key, vars) => host.t(key, vars);

/** Open the guide page `name` in the default browser; a failure goes to `onError`. */
function openHelp(name) {
  if (!host) {
    return;
  }
  host.core.invoke("about_open", { link: { help: name } }).catch((e) => {
    host.onError(t("help.failed", { cause: e?.detail ?? e?.message ?? String(e) }));
  });
}

/** The name of the page the focus is in: the top open dialog's, else the window's. */
function currentPage() {
  const open = [...document.querySelectorAll("dialog[open]")].pop();
  return (open ?? document.body).dataset.help;
}

/** A small "?" icon button for the page `name` whose accessible name is `label`. */
function button(name, label) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "help";
  b.setAttribute("aria-label", label);
  b.title = t("help.tooltip", { label });
  // The icon is the window's own help button's, copied (no namespace to spell out here).
  b.append(document.getElementById("help-open").querySelector("svg").cloneNode(true));
  b.addEventListener("click", () => openHelp(name));
  return b;
}

/**
 * The header of a built dialog: its title (`h2` with `id`) and its help button. `name` is the
 * dialog's page; the button's name is "Help: " and the title's text.
 */
export function dialogHead(name, id, title) {
  const head = document.createElement("div");
  head.className = "dialog-head";
  const h = document.createElement("h2");
  h.id = id;
  h.textContent = title;
  head.append(h, button(name, t("help.dialog", { name: title })));
  return head;
}

/**
 * Wire the help controls of the static markup (the buttons with class `help`, named by the
 * `data-label` string and pointing at the page of the nearest `data-help`) and F1. `core` is
 * Tauri's core API, `t` the string lookup, `onError` shows a failure.
 */
export function wireHelp(core, lookup, onError) {
  host = { core, t: lookup, onError };
  for (const b of document.querySelectorAll("button.help")) {
    const label = t(b.dataset.label);
    b.title = t("help.tooltip", { label });
    b.addEventListener("click", () => openHelp(b.closest("[data-help]").dataset.help));
  }
  document.addEventListener("keydown", (e) => {
    if (e.key === "F1" && !e.repeat && !e.ctrlKey && !e.altKey && !e.shiftKey && !e.metaKey) {
      e.preventDefault();
      openHelp(currentPage());
    }
  });
}
