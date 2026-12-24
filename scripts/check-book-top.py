#!/usr/bin/env python3
"""The front page and the download page against mdBook's own frame (E9-2).

  python -I scripts/check-book-top.py DIR          check the built site (DIR is book/book)
  python -I scripts/check-book-top.py --self-test  check that each rule fails on a crafted page

Both pages bring their own style (book/src/site.css), which must fit the frame mdBook puts around them:
- every element of the frame that the style names exists in the page, so an mdBook upgrade that renames one is noticed;
- the invisible strip mdBook lays over the top of the window is hidden: it took every click on the links there;
- every theme of mdBook's list has a palette of its own, so choosing one changes the page.
"""
import pathlib
import re
import sys

PAGES = ("index.html", "download.html")
STRIP = "mdbook-menu-bar-hover-placeholder"


def problems(page):
    """What is wrong with one built page."""
    out = []
    if 'class="lp-site' not in page:
        return ["it is not one of the pages with their own style"]
    css = re.sub(r"/\*.*?\*/", "", "".join(re.findall(r"<style>(.*?)</style>", page, re.S)), flags=re.S)
    ids = set(re.findall(r'\bid="([^"]+)"', page))
    out += [f"the style names #{name}, which the page does not have"
            for name in sorted(set(re.findall(r"#(mdbook-[\w-]+)", css)) - ids)]
    if not re.search(rf"#{STRIP}\s*\{{[^}}]*visibility:\s*hidden", css):
        out.append(f"#{STRIP} is not hidden: it lies over the links at the top and takes their clicks")
    themes = [t for t in re.findall(r'id="mdbook-theme-([\w-]+)"', page) if t not in ("toggle", "list", "default_theme")]
    if not themes:
        out.append("no theme list found")
    seen = {}
    for theme in themes:
        rule = r"(?m)^html\s*\{([^}]*)\}" if theme == "light" else rf"(?m)^html\.{theme}\s*\{{([^}}]*)\}}"
        found = re.search(rule, css)
        colors = dict(re.findall(r"(--[\w-]+):\s*([^;]+);", found.group(1))) if found else {}
        if not {"--paper", "--hero", "--ink"} <= colors.keys():
            out.append(f"the theme '{theme}' has no palette")
            continue
        look = (colors["--paper"], colors["--hero"])
        if look in seen:
            out.append(f"the themes '{seen[look]}' and '{theme}' look the same")
        seen[look] = theme
    return out


def check(site):
    bad = [f"{name}: {what}" for name in PAGES for what in problems((site / name).read_text(encoding="utf-8"))]
    print("\n".join(bad) if bad else f"top of the page: {len(PAGES)} pages ok")
    return 1 if bad else 0


def self_test():
    good = (f'<div id="{STRIP}"></div><div id="mdbook-menu-bar"></div><ul id="mdbook-theme-list">'
            '<button id="mdbook-theme-default_theme"><button id="mdbook-theme-light"><button id="mdbook-theme-navy"></ul>'
            "<style>\nhtml { --paper: #fff; --hero: #eee; --ink: #000; }\nhtml.navy { --paper: #111; --hero: #222; --ink: #fff; }\n"
            f"#{STRIP} {{ visibility: hidden; }}\n#mdbook-menu-bar {{ top: 0; }}\n</style>" '<div class="lp-site lp-home"></div>')
    assert problems(good) == [], problems(good)
    crafted = {
        "a page without the style": (good.replace("lp-site", "x"), "not one of the pages"),
        "an element mdBook renamed": (good.replace('id="mdbook-menu-bar"', 'id="mdbook-bar"'), "names #mdbook-menu-bar,"),
        "the strip left in place": (good.replace("visibility: hidden", "top: 0"), "takes their clicks"),
        "the strip hidden in a comment only": (good.replace("visibility: hidden;", "/* visibility: hidden; */"), "takes their clicks"),
        "no theme list": (re.sub(r'<button id="mdbook-theme-\w+">', "", good), "no theme list"),
        "a theme without a palette": (good.replace('"mdbook-theme-navy">', '"mdbook-theme-navy"><button id="mdbook-theme-ayu">'), "'ayu' has no palette"),
        "two themes that look the same": (good.replace("--paper: #111; --hero: #222;", "--paper: #fff; --hero: #eee;"), "look the same"),
    }
    for name, (page, says) in crafted.items():
        found = problems(page)
        assert any(says in p for p in found), f"{name}: {found}"
        print(f"ok: {name} fails ({next(p for p in found if says in p)})")
    print("top of the page self-test: ok")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: check-book-top.py DIR | --self-test")
    sys.exit(self_test() if sys.argv[1] == "--self-test" else check(pathlib.Path(sys.argv[1])))
