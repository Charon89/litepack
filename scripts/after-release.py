"""What the repository says about the latest published release: winget's manifests and the download page's links (E7-9).

    python -I scripts/after-release.py 0.0.3       # after publishing v0.0.3: reads it with gh, writes the five files
    python -I scripts/after-release.py --check     # offline: the committed files say what packaging/release.json says
    python -I scripts/after-release.py --self-test

The version, the date, the file names, their SHA-256 and their sizes come from the published release; none is typed. They
are kept in packaging/release.json, and --check compares the manifests and the page with that record; being offline, it
cannot see that a newer release exists. The script refuses a draft, a pre-release and a release GitHub does not mark as the latest. It publishes nothing: sending the
manifests to microsoft/winget-pkgs is the owner's step (docs/RELEASING.md). The standard library only.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RECORD = ROOT / "packaging/release.json"
WINGET = ROOT / "packaging/winget"
DOWNLOAD = ROOT / "book/src/download.md"
REPO = "Charon89/litepack"
SITE = "https://charon89.github.io/litepack/"
PACKAGE = "DmytroAndriushchenko.LitePack"
SCHEMA = "1.28.0"  # the version microsoft/winget-pkgs' pull request template names
# The six files people download, as (key, file name) with the version left open.
FILES = {
    "x64-setup": "LitePack_{v}_x64-setup.exe",
    "arm64-setup": "LitePack_{v}_arm64-setup.exe",
    "x64-portable": "litepack-{v}-windows-x64-portable.zip",
    "arm64-portable": "litepack-{v}-windows-arm64-portable.zip",
    "x64-cli": "litepack-{v}-windows-x64-cli.zip",
    "arm64-cli": "litepack-{v}-windows-arm64-cli.zip",
}
MONTHS = "January February March April May June July August September October November December".split()


def names(version):
    return {key: name.format(v=version) for key, name in FILES.items()}


def address(version, name):
    return f"https://github.com/{REPO}/releases/download/v{version}/{name}"


def manifest(kind, version, lines):
    head = [f"# yaml-language-server: $schema=https://aka.ms/winget-manifest.{kind}.{SCHEMA}.schema.json", "",
            f"PackageIdentifier: {PACKAGE}", f"PackageVersion: {version}"]
    return "\n".join([*head, *lines, f"ManifestType: {kind}", f"ManifestVersion: {SCHEMA}"]) + "\n"


def manifests(release):
    """{file name: text} of winget's three manifests."""
    v, sums, files = release["version"], release["sha256"], names(release["version"])
    installers = []
    for arch in ("x64", "arm64"):
        name = files[f"{arch}-setup"]
        installers += [f"- Architecture: {arch}", f"  InstallerUrl: {address(v, name)}",
                       f"  InstallerSha256: {sums[name].upper()}"]
    installer = manifest("installer", v, [
        "Platform:", "- Windows.Desktop",
        "MinimumOSVersion: 10.0.19045.0",
        "InstallerType: nullsoft",
        "Scope: user",
        "UpgradeBehavior: install",
        "Commands:", "- lpk",
        "FileExtensions:", "- lpk",
        "ProductCode: LitePack",
        f"ReleaseDate: {release['date']}",
        "Installers:", *installers])
    locale = manifest("defaultLocale", v, [
        "PackageLocale: en-US",
        "Publisher: Dmytro Andriushchenko",
        f"PublisherUrl: https://github.com/{REPO.split('/')[0]}",
        f"PublisherSupportUrl: https://github.com/{REPO}/issues",
        f"PrivacyUrl: {SITE}privacy.html",
        "PackageName: LitePack",
        f"PackageUrl: {SITE}",
        "License: Apache-2.0 OR MIT",
        f"LicenseUrl: https://github.com/{REPO}/blob/v{v}/LICENSE-APACHE",
        "Copyright: Copyright (c) 2026 LitePack contributors",
        f"CopyrightUrl: https://github.com/{REPO}/blob/v{v}/LICENSE-MIT",
        "ShortDescription: An archiver that also shrinks photos, PDFs and Office files, and gives them back bit for bit.",
        "Description: |-",
        "  LitePack repacks files that are already compressed inside, such as JPEG, PDF, Office and PNG files, and rebuilds",
        "  them bit for bit when you extract them. It stores repeated data once, can encrypt an archive and its file names,",
        "  and can add recovery records that repair damage. It opens ZIP, 7z, RAR, tar, ISO and more, and exports to ZIP and",
        "  7z. It comes with an app, an Explorer right-click menu and the lpk command line tool.",
        "Moniker: litepack",
        "Tags:", *(f"- {tag}" for tag in ("7z", "archive", "archiver", "backup", "compression", "encryption", "extract",
                                          "jpeg", "lpk", "pdf", "rar", "unzip", "zip")),
        f"ReleaseNotesUrl: https://github.com/{REPO}/releases/tag/v{v}",
        "Documentations:", "- DocumentLabel: Guide", f"  DocumentUrl: {SITE}guide/index.html"])
    return {
        f"{PACKAGE}.yaml": manifest("version", v, ["DefaultLocale: en-US"]),
        f"{PACKAGE}.installer.yaml": installer,
        f"{PACKAGE}.locale.en-US.yaml": locale,
    }


def spoken(date):
    year, month, day = date.split("-")
    return f"{int(day)} {MONTHS[int(month) - 1]} {year}"


def page_parts(release):
    """The download page's generated parts, by name: the installer's buttons, and the files that need no installation."""
    v, files, size = release["version"], names(release["version"]), release["size"]

    def link(key, text, css="", pc=""):
        name = files[key]
        return f'<a{css} href="{address(v, name)}">{text}<small>{pc}{size[name] / 1e6:.1f} MB</small></a>'

    def row(title, about, kind):
        return ['<div class="lp-file">', f"<div><h3>{title}</h3><p>{about}</p></div>",
                f'<p class="lp-pair">{link(f"x64-{kind}", "Intel or AMD")}{link(f"arm64-{kind}", "Windows on ARM")}</p>', "</div>"]

    return {
        "installer": [
            '<div class="lp-actions">' + link("x64-setup", "Download the installer", ' class="lp-main"', "Intel or AMD, ")
            + link("arm64-setup", "For Windows on ARM") + "</div>",
            f'<p class="lp-note">Version {v}, released on {spoken(release["date"])}. '
            f'<a href="https://github.com/{REPO}/releases/tag/v{v}">What is new</a></p>'],
        "files": [
            '<div class="lp-files">',
            *row("Portable", "Unzip it anywhere, even on a USB stick, and run <code>LitePack\\lpk-gui.exe</code>. Its settings "
                 "stay beside it.", "portable"),
            *row("Command line only", "<code>lpk.exe</code> without the app, for scripts and servers. "
                 'See <a href="cli/lpk.html">the lpk command</a>.', "cli"),
            "</div>"],
    }


def marks(name):
    return f"<!-- Generated by scripts/after-release.py: {name} -->", f"<!-- Generated: end {name} -->"


def fill(page, release):
    """The page with both generated parts written for the release; None when a part's marks are not there exactly once."""
    for name, lines in page_parts(release).items():
        begin, end = marks(name)
        if page.count(begin) != 1 or page.count(end) != 1 or page.index(begin) > page.index(end):
            return None
        page = page[:page.index(begin)] + "\n".join([begin, *lines, end]) + page[page.index(end) + len(end):]
    return page


def gh(*args):
    return subprocess.run(["gh", *args, "--repo", REPO], check=True, capture_output=True, text=True, encoding="utf-8").stdout


def published(version):
    """The published release's version, date, SHA-256 values and sizes; exits when it is not the latest public one."""
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        sys.exit(f"not a final version: {version}")
    data = json.loads(gh("release", "view", f"v{version}", "--json", "tagName,isDraft,isPrerelease,publishedAt,assets"))
    latest = json.loads(gh("release", "list", "--json", "tagName,isLatest", "--limit", "100"))
    if data["isDraft"] or data["isPrerelease"] or [r["tagName"] for r in latest if r["isLatest"]] != [data["tagName"]]:
        sys.exit(f"v{version} is not the latest published release")
    sums = {}
    for line in gh("release", "download", f"v{version}", "--pattern", "SHA256SUMS", "--output", "-").splitlines():
        value, name = re.fullmatch(r"([0-9a-f]{64})  (\S+)", line).groups()
        sums[name] = value
    assets = {a["name"]: a for a in data["assets"]}
    size = {}
    for name in names(version).values():
        # GitHub's own digest of the uploaded file must be the one the release's SHA256SUMS gives.
        if name not in sums or name not in assets or assets[name].get("digest") != f"sha256:{sums[name]}":
            sys.exit(f"{name}: not in the release, or its digest is not the one of SHA256SUMS")
        size[name] = assets[name]["size"]
    return {"version": version, "date": data["publishedAt"][:10], "size": size, "sha256": {name: sums[name] for name in size}}


def problems(release, texts, page):
    """What in the committed manifests and on the download page is not what the release's record gives."""
    files = set(names(release["version"]).values())
    if set(release["size"]) != files or set(release["sha256"]) != files:
        return ["packaging/release.json does not hold the six files of its version"]
    wanted = manifests(release)
    bad = [f"{name}: not one of winget's three manifests" for name in sorted(set(texts) - set(wanted))]
    bad += [f"{name} is not what the script writes" for name, text in wanted.items() if texts.get(name) != text]
    if fill(page, release) != page:
        bad.append("a generated part of the download page is not what the script writes")
    # Outside the generated parts the page names no release and no file of one: such a link would grow old unseen.
    rest = page
    for name in page_parts(release):
        begin, end = marks(name)
        rest = rest.partition(begin)[0] + rest.partition(end)[2]
    if "/releases/download/" in rest or "/releases/tag/" in rest:
        bad.append("a link to one release beside the generated parts of the download page")
    return bad


def committed():
    return (json.loads(RECORD.read_text(encoding="utf-8")), {p.name: p.read_text(encoding="utf-8") for p in sorted(WINGET.glob("*.yaml"))},
            DOWNLOAD.read_text(encoding="utf-8"))


def self_test():
    files = names("1.2.3")
    release = {"version": "1.2.3", "date": "2027-01-05", "size": {n: 11_737_776 for n in files.values()},
               "sha256": {n: f"{i:064x}" for i, n in enumerate(files.values(), 10)}}
    empty = "# Download\n\n" + "\n\nText.\n\n".join("\n".join(marks(name)) for name in page_parts(release)) + "\n"
    texts, page = manifests(release), fill(empty, release)
    assert problems(release, texts, page) == [], problems(release, texts, page)
    assert "released on 5 January 2027" in page and "11.7 MB" in page
    inst = f"{PACKAGE}.installer.yaml"
    x64, arm64 = f"{10:064X}", f"{11:064X}"
    swapped = texts[inst].replace(x64, "-").replace(arm64, x64).replace("-\n- Architecture: arm64", arm64 + "\n- Architecture: arm64")
    assert swapped.count(x64) == swapped.count(arm64) == 1 and swapped != texts[inst]
    cases = {
        "another version in one manifest": ({**texts, inst: texts[inst].replace("PackageVersion: 1.2.3", "PackageVersion: 1.2.4")}, page),
        "one SHA-256 for both installers": ({**texts, inst: texts[inst].replace(arm64, x64)}, page),
        "the two SHA-256 values swapped": ({**texts, inst: swapped}, page),
        "a SHA-256 of zeros": ({**texts, inst: texts[inst].replace(x64, "0" * 64)}, page),
        "another date on the page": (texts, page.replace("5 January", "6 January")),
        "another size on the page": (texts, page.replace("11.7 MB", "99.9 MB", 1)),
        "an old version's link on the page": (texts, page.replace("download/v1.2.3/LitePack_1.2.3_x64", "download/v1.2.2/LitePack_1.2.2_x64")),
        "another repository on the page": (texts, page.replace(REPO, "someone/litepack")),
        "a manifest missing": ({k: t for k, t in texts.items() if k != inst}, page),
        "a stray manifest": ({**texts, "Other.yaml": ""}, page),
        "a generated part removed": (texts, page.replace(marks("files")[0], "")),
        "a download link beside it": (texts, page + f'<a href="{address("1.2.3", files["x64-cli"])}">x</a>'),
        "an old release's page beside it": (texts, page + f'<a href="https://github.com/{REPO}/releases/tag/v1.2.2">x</a>'),
    }
    for name, case in cases.items():
        assert problems(release, *case), f"not found: {name}"
    assert problems({**release, "size": {}}, texts, page), "not found: a record without its files"
    print(f"after-release self-test: {len(cases) + 1} planted differences found")


def main(args):
    if args == ["--self-test"]:
        return self_test()
    if args == ["--check"]:
        bad = problems(*committed())
        if bad:
            sys.exit("\n".join(bad))
        return print("after-release: winget's manifests and the download page say what packaging/release.json says")
    if len(args) != 1 or args[0].startswith("-"):
        sys.exit(__doc__)
    release = published(args[0].removeprefix("v"))
    WINGET.mkdir(parents=True, exist_ok=True)
    RECORD.write_text(json.dumps(release, indent=2) + "\n", encoding="utf-8", newline="\n")
    for name, text in manifests(release).items():
        (WINGET / name).write_text(text, encoding="utf-8", newline="\n")
    page = fill(DOWNLOAD.read_text(encoding="utf-8"), release)
    if page is None:
        sys.exit("the download page lacks a generated part")
    DOWNLOAD.write_text(page, encoding="utf-8", newline="\n")
    print(f"wrote packaging/release.json, winget's manifests and the download page's links for {release['version']}; now: winget validate --manifest packaging/winget")


if __name__ == "__main__":
    main(sys.argv[1:])
