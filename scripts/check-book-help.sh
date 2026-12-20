#!/usr/bin/env bash
# E9-5: every dialog's help link reaches a page of the built book.
#   bash scripts/check-book-help.sh DIR          check the built site (DIR is book/book)
#   bash scripts/check-book-help.sh --self-test  check that each rule fails on a crafted site
# The links are read from crates/lpk-gui/src/help.rs (HelpPage::url, the one list the GUI sends names from; its cargo
# tests check the same pages against book/src and the frontend). A link is
# https://charon89.github.io/litepack/guide/NAME.html with an optional #anchor. NAME is the dialog's name in the
# failure message. The page must exist in DIR/guide/, and an anchor must be an id attribute of it. At least one
# link must be found, so a rename of the function cannot turn the check into a no-op.
set -euo pipefail

here="$(cd "$(dirname "$0")/.." && pwd)"

check() {
  local src="$1" dir="$2" found=0 fail=0 url rest name page anchor
  [ -d "$dir" ] || { echo "no built site at $dir"; return 1; }
  while IFS= read -r url; do
    found=$((found + 1))
    rest="${url#https://charon89.github.io/litepack/}"
    page="${rest%%#*}"
    anchor=""
    case "$rest" in *'#'*) anchor="${rest#*#}" ;; esac
    name="$(basename "$page" .html)"
    if [ ! -f "$dir/$page" ]; then
      echo "dialog '$name': its help page $page is not in the built book"; fail=1; continue
    fi
    # mdBook puts <h1 class="menu-title"> on every page; a chapter's own heading has an id.
    if ! grep -q '<h1 id=' "$dir/$page"; then
      echo "dialog '$name': $page has no heading of its own"; fail=1
    fi
    if [ -n "$anchor" ] && ! grep -Eq "id=\"$anchor\"" "$dir/$page"; then
      echo "dialog '$name': $page has no anchor #$anchor"; fail=1
    fi
  done < <(grep -Eo 'https://charon89\.github\.io/litepack/guide/[A-Za-z0-9_-]+\.html(#[A-Za-z0-9_-]+)?' "$src" | sort -u)
  if [ "$found" -eq 0 ]; then echo "no help links found in $src"; return 1; fi
  [ "$fail" -eq 0 ] && echo "help check: $found dialog pages ok"
  return "$fail"
}

self_test() {
  local tmp; tmp="$(mktemp -d)"
  trap 'rm -rf "$tmp"' RETURN
  mkdir -p "$tmp/site/guide"
  printf '%s\n' 'x "https://charon89.github.io/litepack/guide/one.html"' \
    'x "https://charon89.github.io/litepack/guide/two.html#part"' > "$tmp/help.rs"
  printf '<h1 class="menu-title">B</h1><h1 id="one">One</h1>\n' > "$tmp/site/guide/one.html"
  printf '<h1 id="two">Two</h1><h2 id="part">P</h2>\n' > "$tmp/site/guide/two.html"
  check "$tmp/help.rs" "$tmp/site" >/dev/null || { echo "self-test: a good site failed"; return 1; }
  rm "$tmp/site/guide/one.html"
  if check "$tmp/help.rs" "$tmp/site" >/dev/null; then echo "self-test: a missing page passed"; return 1; fi
  printf '<h1 id="one">One</h1>\n' > "$tmp/site/guide/one.html"
  printf '<h1 id="two">Two</h1>\n' > "$tmp/site/guide/two.html"
  if check "$tmp/help.rs" "$tmp/site" >/dev/null; then echo "self-test: a missing anchor passed"; return 1; fi
  printf '<h1 class="menu-title">B</h1>\n' > "$tmp/site/guide/one.html"
  printf '<h1 id="two">Two</h1><h2 id="part">P</h2>\n' > "$tmp/site/guide/two.html"
  if check "$tmp/help.rs" "$tmp/site" >/dev/null; then echo "self-test: a page without its own heading passed"; return 1; fi
  : > "$tmp/empty.rs"
  if check "$tmp/empty.rs" "$tmp/site" >/dev/null; then echo "self-test: no links passed"; return 1; fi
  echo "help check self-test: ok"
}

case "${1:-}" in
  --self-test) self_test ;;
  "") echo "usage: check-book-help.sh DIR | --self-test"; exit 2 ;;
  *) check "$here/crates/lpk-gui/src/help.rs" "$1" ;;
esac
