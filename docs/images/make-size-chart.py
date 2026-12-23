"""Draws the README's size chart, size-light.svg and size-dark.svg, from the committed benchmark report.

    python -I docs/images/make-size-chart.py            # writes the two files beside this script
    python -I docs/images/make-size-chart.py --check    # exits 1 when they are not what the report gives

Every number is read from REPORT's two blended tables; none is typed here. The standard library only.
"""

import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPORT = HERE.parents[1] / "bench/reports/phase1-2026-10-30-full.md"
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


def sizes(text, mix):
    """{setting: percent} of one blended table."""
    table = text.split(f"### Mix `{mix}`", 1)[1].split("\n### ", 1)[0]
    found = re.findall(r"^\| ([\w/-]+)(?: \*)? \| (\d+\.\d)% \[", table, re.M)
    return {tool: float(size) for tool, size in found if tool in TOOLS}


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


def main():
    text = REPORT.read_text(encoding="utf-8")
    stale = []
    for theme in THEMES:
        path, svg = HERE / f"size-{theme}.svg", draw(text, theme)
        if "--check" in sys.argv:
            if not path.is_file() or path.read_text(encoding="utf-8") != svg:
                stale.append(path.name)
        else:
            path.write_text(svg, encoding="utf-8", newline="\n")
            print("wrote", path.name)
    if stale:
        sys.exit(f"not what the report gives: {', '.join(stale)}")


if __name__ == "__main__":
    main()
