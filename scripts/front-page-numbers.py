"""The measured numbers of the site's front page and the README, from the committed benchmark report (E9-2).

    python -I scripts/front-page-numbers.py            # writes the README's two charts and the front page's parts
    python -I scripts/front-page-numbers.py --check    # exits 1 when a chart, the table, the README or a page differs
    python -I scripts/front-page-numbers.py --self-test

Every number is read from REPORT's blended tables; none is typed. --check also fails on any other digit on the front
page and the download page, outside the names and dates of PLAIN, and when the front page does not link REPORT. The
standard library only.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "bench/reports/phase1-2026-10-30-full.md"
IMAGES = ROOT / "book/src/images"
FRONT, DOWNLOAD = ROOT / "book/src/introduction.md", ROOT / "book/src/download.md"
# What may hold a digit on the pages besides the generated part: names, versions of Windows, the measurement's date.
PLAIN = ["7-Zip", "7z", "x64", "ARM64", "arm64", "SHA256SUMS", "SHA-256", "Windows 10", "Windows 11", "22H2",
         "Intel Core Ultra 9 285K", "28 and 30 October 2026", "Charon89"]
TOOLS = {
    "lpk/balanced": ("LitePack Balanced", True),
    "lpk/fast": ("LitePack Fast", True),
    "7z/ultra": ("7-Zip Ultra", False),
    "rar/best-solid": ("WinRAR Best, solid", False),
}
MIXES = {"photo-doc": "Photos and documents", "developer": "Code, logs and backups"}
THEMES = {
    "light": {"ink": "#191919", "soft": "#666666", "ours": "#257de0", "other": "#aeb8c4", "line": "#d5dae0"},
    "dark": {"ink": "#efefef", "soft": "#9c9c9c", "ours": "#338ced", "other": "#56626f", "line": "#3a424b"},
}
WIDTH, LABEL, BAR, STEP, SCALE = 760, 178, 20, 32, 4.9  # SCALE: pixels per percent


def blended(text, mix):
    """{setting: (size %, packing MB/s, unpacking MB/s)} of one blended table, as the report prints them."""
    table = text.split(f"### Mix `{mix}`", 1)[1].split("\n### ", 1)[0]
    figure = r"(\d+\.\d)"
    found = re.findall(rf"^\| ([\w/-]+)(?: \*)? \| {figure}% \[[^|]*\| {figure} \[[^|]*\| {figure} \[", table, re.M)
    return {tool: tuple(rest) for tool, *rest in found if tool in TOOLS}


def sizes(text, mix):
    """{setting: percent} of one blended table."""
    return {tool: float(row[0]) for tool, row in blended(text, mix).items()}


def bar(x, y, w, h, fill):
    """Square at the baseline, rounded at the data end."""
    r = 4
    return (f'<path d="M{x} {y}h{w - r:.1f}a{r} {r} 0 0 1 {r} {r}v{h - 2 * r}a{r} {r} 0 0 1 -{r} {r}h-{w - r:.1f}z" '
            f'fill="{fill}"/>')


def draw(text, theme):
    c, out, y, alt = THEMES[theme], [], 24, []
    out.append(f'<text x="0" y="{y}" class="title">Archive size, in % of the original files</text>')
    out.append(f'<text x="0" y="{y + 20}" class="soft">Shorter is smaller.</text>')
    y += 58
    for mix, title in MIXES.items():
        rows = sorted(sizes(text, mix).items(), key=lambda r: r[1])
        assert len(rows) == len(TOOLS), (mix, rows)
        out.append(f'<text x="0" y="{y}" class="head">{title}</text>')
        y += 14
        top = y
        for tool, size in rows:
            name, ours = TOOLS[tool]
            mid = y + BAR / 2 + 5
            weight = " ours" if ours else ""
            out.append(f'<text x="{LABEL - 12}" y="{mid:.0f}" text-anchor="end" class="name{weight}">{name}</text>')
            out.append(bar(LABEL, y, size * SCALE, BAR, c["ours"] if ours else c["other"]))
            out.append(f'<text x="{LABEL + size * SCALE + 8:.1f}" y="{mid:.0f}" class="value{weight}">{size}%</text>')
            alt.append(f"{title}, {name}: {size}%")
            y += STEP
        out.append(f'<path d="M{LABEL} {top - 4}V{y - STEP + BAR + 4}" stroke="{c["line"]}"/>')
        y += 30
    height = y - 24
    style = (f'text{{font-family:"Segoe UI",system-ui,-apple-system,Helvetica,Arial,sans-serif;font-size:14px;fill:{c["ink"]}}}'
             f'.title{{font-size:17px;font-weight:600}}.head{{font-size:15px;font-weight:600}}.soft,.name{{fill:{c["soft"]}}}'
             f'.ours{{fill:{c["ink"]};font-weight:600}}.value{{font-variant-numeric:tabular-nums}}')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" width="{WIDTH}" height="{height}" '
            f'role="img"><title>{"; ".join(alt)}</title><style>{style}</style>\n' + "\n".join(out) + "\n</svg>\n")


def table_rows(text):
    """The rows of the photos-and-documents table: the README and the front page hold the same ones."""
    rows = blended(text, "photo-doc")
    assert set(rows) == set(TOOLS), rows
    order = ["lpk/fast", "lpk/balanced", "7z/ultra", "rar/best-solid"]
    return ["| " + (f"**{TOOLS[t][0]}**" if TOOLS[t][1] else TOOLS[t][0]) + f" | {rows[t][0]}% | {rows[t][1]} MB/s | {rows[t][2]} MB/s |"
            for t in order]


def bars(text, mix, title):
    """One mix's sizes as page text with a bar each (site.css draws it from --v), the smallest first."""
    out = [f"<div><h3>{title}</h3>", "<ul>"]
    for tool, size in sorted(sizes(text, mix).items(), key=lambda r: r[1]):
        name, ours = TOOLS[tool]
        out.append(f'<li{" class=" + chr(34) + "lp-ours" + chr(34) if ours else ""} style="--v:{size}"><span>{name}</span><span>{size}%</span></li>')
    return [*out, "</ul></div>"]


def generated(text):
    """The front page's generated parts, by name."""
    photo = sizes(text, "photo-doc")
    ours, other = photo["lpk/balanced"], photo["7z/ultra"]
    return {
        # The tape at the top, and the middle picture of the three steps, are drawn at the measured size.
        "tape": [f"<style>.lp-home {{ --ours: {ours}; --other: {other}; }}</style>",
                 '<div class="lp-tape" aria-hidden="true"><i></i><b></b></div>',
                 f'<p class="lp-said"><strong>In our test, {MIXES["photo-doc"].lower()} packed to {ours}% of their size</strong> with Balanced. '
                 f'The upright line is 7-Zip Ultra, at {other}%. <a href="#how-small-and-how-fast">How this was measured</a></p>'],
        "sizes": ["<p>Archive size, in % of the original files. Shorter is smaller.</p>", '<div class="lp-charts">',
                  *(line for mix, title in MIXES.items() for line in bars(text, mix, title)), "</div>"],
        "speeds": ["", "A smaller archive can take longer to make. For the photos and documents above:", "",
                   "| | Archive size | Packing | Unpacking |", "|---|--:|--:|--:|", *table_rows(text), ""],
    }


def marks(name):
    return f"<!-- Generated by scripts/front-page-numbers.py: {name} -->", f"<!-- Generated: end {name} -->"


def fill(page, text):
    """The page with every generated part written from the report; None when a part's marks are not there exactly once."""
    for name, lines in generated(text).items():
        begin, end = marks(name)
        if page.count(begin) != 1 or page.count(end) != 1 or page.index(begin) > page.index(end):
            return None
        page = page[:page.index(begin)] + "\n".join([begin, *lines, end]) + page[page.index(end) + len(end):]
    return page


def by_hand(page):
    """The page without its generated parts, this script's or after-release.py's (which has a --check of its own)."""
    return re.sub(r"<!-- Generated by scripts/(?:front-page-numbers|after-release)\.py: (\w+) -->.*?<!-- Generated: end \1 -->", "", page, flags=re.S)


def other_digits(page):
    """The lines that still hold a digit once styles, tags (not their alternative texts), links' targets and PLAIN are gone."""
    page = re.sub(r"<style>.*?</style>", "", page, flags=re.S)
    page = re.sub(r'<[^>]*?\balt="([^"]*)"[^>]*>', r"\1", page)
    page = re.sub(r"<[^>]*>", "", page)
    page = re.sub(r"\]\([^)]*\)", "]", page)
    for word in PLAIN:
        page = re.sub(rf"(?<![A-Za-z0-9.]){re.escape(word)}(?![A-Za-z0-9%]|\.\d)", "", page)
    return [line.strip() for line in page.splitlines() if re.search(r"\d", line)]


def problems(text, front, download, readme, charts):
    """What differs from the report."""
    bad = [f"{name} is not what the report gives" for name, svg in charts.items() if svg != draw(text, name[5:-4])]
    filled = fill(front, text)
    if filled is None:
        return bad + ["the front page lacks a generated part"]
    if filled != front:
        bad.append("a generated part of the front page is not what the report gives")
    if f"/{REPORT.relative_to(ROOT).as_posix()})" not in by_hand(front):
        bad.append("the front page does not link the report")
    bad += [f"a number that is not from the report, front page: {line}" for line in other_digits(by_hand(front))]
    bad += [f"a number that is not from the report, download page: {line}" for line in other_digits(by_hand(download))]
    bad += [f"not in the README: {row}" for row in table_rows(text) if row not in readme.splitlines()]
    return bad


def read(path):
    return path.read_text(encoding="utf-8")


def self_test():
    text, front, download, readme = read(REPORT), read(FRONT), read(DOWNLOAD), read(ROOT / "README.md")
    charts = {f"size-{theme}.svg": draw(text, theme) for theme in THEMES}
    assert problems(text, front, download, readme, charts) == [], problems(text, front, download, readme, charts)
    first = table_rows(text)[0]
    worse = first.replace("%", "9%", 1)
    end = marks("speeds")[1]
    shown = f"{sizes(text, 'photo-doc')['lpk/balanced']}%"
    cases = {
        "a figure changed in the front page's table": (front.replace(first, worse), download, readme, charts),
        "a figure typed beside the table": (front.replace(end, end + "\n\nIt is 12% smaller."), download, readme, charts),
        "a figure changed in the headline's bar": (front.replace(f"packed to {shown}", "packed to 50.0%"), download, readme, charts),
        "a bar drawn at another length": (front.replace("--v:", "--v:1", 1), download, readme, charts),
        "a figure in an alternative text": (front.replace('alt="LitePack', 'alt="3 times smaller. LitePack', 1), download, readme, charts),
        "a figure on the download page": (front, download + "\nTwice as fast: 2x.\n", readme, charts),
        "a figure hidden behind a plain name": (front, download + "\nWindows 10% faster.\n", readme, charts),
        "a figure changed in the README": (front, download, readme.replace(first, worse), charts),
        "another report linked": (front.replace(REPORT.name, "other.md"), download, readme, charts),
        "a chart from other numbers": (front, download, readme, {**charts, "size-dark.svg": charts["size-light.svg"]}),
        "a generated part removed": (front.replace(marks("tape")[0], ""), download, readme, charts),
        "the report changed": None,
    }
    for name, case in cases.items():
        found = problems(text.replace("| lpk/fast * | 71.1%", "| lpk/fast * | 71.2%"), front, download, readme, charts) if case is None \
            else problems(text, *case)
        assert found, f"not found: {name}"
    print(f"front-page-numbers self-test: {len(cases)} planted differences found")


def main():
    if "--self-test" in sys.argv:
        return self_test()
    text = read(REPORT)
    if "--check" in sys.argv:
        charts = {f"size-{theme}.svg": read(IMAGES / f"size-{theme}.svg") for theme in THEMES}
        bad = problems(text, read(FRONT), read(DOWNLOAD), read(ROOT / "README.md"), charts)
        if bad:
            sys.exit("\n".join(bad))
        return print(f"front page numbers: as in {REPORT.name}")
    for theme in THEMES:
        (IMAGES / f"size-{theme}.svg").write_text(draw(text, theme), encoding="utf-8", newline="\n")
    page = fill(read(FRONT), text)
    if page is None:
        sys.exit("the front page lacks a generated part")
    FRONT.write_text(page, encoding="utf-8", newline="\n")
    print("wrote the README's charts and the front page's parts")


if __name__ == "__main__":
    main()
