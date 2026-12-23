"""E7-2 part 1d (release.yml's build and assemble jobs; the SBOM half of PLAN's E8-6): one CycloneDX SBOM per shipped
binary, as one release asset.

    python -I scripts/e7-sboms.py collect --target <triple> --version <v> --root <checkout> --out <dir> <raw dir>...
    python -I scripts/e7-sboms.py pack --version <v> --timestamp <seconds> --x64 <dir> --arm64 <dir> --out <dir>
    python -I scripts/e7-sboms.py check <zip>
    python -I scripts/e7-sboms.py --self-test

`collect`: every `*.cdx.json` under the raw dirs (what `cargo cyclonedx --describe binaries --format json` wrote,
moved out of the source tree by scripts/e7-release-build.sh) is named `<binary>_bin.cdx.json` or
`<binary>_cdylib.cdx.json` by cargo-cyclonedx. The six shipped binaries' (SHIPPED: lpk, lpk-check, lpk-worker,
lpk-worker-libarchive, lpk_shell, lpk-gui) are written to `<out>/<binary>.cdx.json` with the checkout `<checkout>`
(as `cygpath -m` prints it) rewritten to `/lpk` in every string, in every spelling (separators, percent-encoding,
letter case; R394), given a serial number (below), and re-serialised with an indent of two; the SBOMs of the workspace's binaries that are not
shipped (NOT_SHIPPED: the bench, the test helpers) are left out by name. It fails, writing nothing, on a shipped SBOM
missing or found twice, on an SBOM of any other binary (an extra one: a new binary target must be classed here
first), on `<out>` not empty, and on an SBOM that is not valid (below), the checkout, the cargo home and the user
profile (from the environment) forbidden in it.

The serial number: cargo-cyclonedx writes none under SOURCE_DATE_EPOCH (it would be random), but `actions/attest` takes
no CycloneDX SBOM without one (release run 51230682779). `collect` sets a UUID of the SBOM's own content (version 5, over
the SHA-256 of the document without it), so the same build still gives the same bytes.

Valid: JSON with `bomFormat` "CycloneDX" and `specVersion` SPEC_VERSION (the `--spec-version` the build passes), the
`serialNumber` its content gives,
`metadata.component.name` the binary's name and its `version` the release's, a `dependencies` entry whose `ref` is
`metadata.component.bom-ref`, a non-empty `components` list (for lpk-gui holding `tauri-plugin-updater`, the marker
of its updater feature as built), the `cdx:rustc:sbom:target:triple` property of `metadata` the target triple it was
made for, and no Windows absolute path (`X:/`, `X:\\`, percent-encoded or not) in any string.

`pack`: writes `<out>/litepack-<v>-sbom.zip` (e7-assets.py's `sbom_name`) with the folders `x64/` and `arm64/`, each
holding the six `<binary>.cdx.json` of that architecture's `collect` (each checked again). Deterministic as
scripts/make-zips.py's zips: sorted entries, the one timestamp (the source commit's time), fixed attributes, Deflate.

`check`: the zip, named `litepack-<v>-sbom.zip`, holds exactly the two folders and the 12 SBOMs, six per
architecture, each valid for its triple and `<v>`.

Each command exits 1 naming every failure. The standard library only.
"""

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
import uuid
import zipfile
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent

SHIPPED = ("lpk", "lpk-check", "lpk-worker", "lpk-worker-libarchive", "lpk_shell", "lpk-gui")
# The workspace binaries cargo-cyclonedx describes that are not shipped (repro-build.sh's list of what ships).
NOT_SHIPPED = ("lpk-bench", "lpk-fake-archiver", "lpk-decode", "lpk-procstat-probe", "lpk-sandbox-testworker",
               "lpk-test-worker")
TRIPLES = {"x64": "x86_64-pc-windows-msvc", "arm64": "aarch64-pc-windows-msvc"}
SPEC_VERSION = "1.5"
TRIPLE_PROPERTY = "cdx:rustc:sbom:target:triple"
SUFFIX = ".cdx.json"
RAW_RE = re.compile(r"^(?P<bin>.+)_(?:bin|cdylib)\.cdx\.json$")
ZIP_PRODUCT = "litepack"
VERSION_RE = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+-]*")
ZIP_RE = re.compile(r"^litepack-(?P<v>[0-9A-Za-z][0-9A-Za-z.+-]*)-sbom\.zip$")


class Fail(Exception):
    pass


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def zip_name(version):
    if not VERSION_RE.fullmatch(version):
        raise Fail(f"unusable version {version!r}")
    return f"{ZIP_PRODUCT}-{version}-sbom.zip"


def path_pattern(path):
    """A regex matching `path` in any spelling cargo-cyclonedx may write it: each separator `/`, `\\`, `%2F` or `%5C`,
    each other character itself or percent-encoded (UTF-8 bytes), any letter case (Windows paths are case-blind), with
    the third `/` of a `file:///D:/...` (or `%2F` of `file%3A%2F%2F%2FD%3A...`) taken with it, so that `file:///D:/x`
    and `file://D:\\x` both become `file:///lpk...` (a URL's `file:///` kept, never `file://lpk`, which would name a
    host). The root must end there (R397): the end of the string, or a separator or URL delimiter in any spelling
    (ROOT_END), so that `<root>2/...` or `<root>-old/...` is not taken for the root."""
    parts = []
    for c in str(path).rstrip("/\\"):
        if c in "/\\":
            parts.append(r"(?:/|\\|%2F|%5C)")
        else:
            enc = "".join(f"%{b:02X}" for b in c.encode("utf-8"))
            alts = [re.escape(c), re.escape(enc)] + ([r"\+"] if c == " " else [])
            parts.append("(?:" + "|".join(alts) + ")")
    return re.compile(r"(?:(?<=//)/|(?<=%2F%2F)%2F)?" + "".join(parts) + ROOT_END, re.IGNORECASE)


# What may follow the root in a match (R397): the end, or a separator or URL delimiter, plain or percent-encoded.
ROOT_END = r'(?=$|/|\\|#|\?|&|"|%2F|%5C|%23|%3F|%26)'
# A root that is only a drive (`W:`, `W:/`): refused, it would rewrite every `w:`.
DRIVE_ONLY_RE = re.compile(r"[A-Za-z]:[/\\]*")
# A Windows absolute path, plain or percent-encoded (`D:/`, `D:\`, `D%3A%2F`, ...): none may remain in a shipped SBOM.
# The drive letter follows no letter or digit, or follows a percent-encoded `/`, `\` or `:` (whose escape ends in a
# hex digit; R397).
ABSOLUTE_RE = re.compile(r"(?:(?<![A-Za-z0-9])|(?<=%2F)|(?<=%5C)|(?<=%3A))[A-Za-z](?::|%3A)(?:/|\\|%2F|%5C)",
                         re.IGNORECASE)
# The remap prefix of scripts/repro-build.sh (`--remap-path-prefix=<checkout>=/lpk`).
REMAP = "/lpk"
# The marker of the GUI's updater feature (crates/lpk-gui/tests/updater_feature.rs).
GUI_UPDATER = "tauri-plugin-updater"


def strings(node):
    """Every string in a JSON value, its keys included."""
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from strings(v)


def serial_number(doc):
    """The `serialNumber` of the SBOM `doc`: a UUID of its content without that field, the same for the same content."""
    rest = {k: v for k, v in doc.items() if k != "serialNumber"}
    digest = hashlib.sha256(json.dumps(rest, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    return f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, 'https://github.com/Charon89/litepack/sbom/' + digest)}"


def rewrite(data, root):
    """The SBOM bytes `data` with the checkout `root`, in every spelling, replaced by REMAP in every string (keys
    included) and the serial number of the result; re-serialised as JSON with an indent of two and a final line end."""
    pat = path_pattern(root)

    def walk(node):
        if isinstance(node, str):
            return pat.sub(REMAP, node)
        if isinstance(node, dict):
            return {walk(k): walk(v) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node

    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        raise Fail(f"not JSON ({e})")
    doc = walk(doc)
    if isinstance(doc, dict):
        serial = serial_number(doc)
        doc = {k: v for k, v in doc.items() if k != "serialNumber"}
        head = {k: doc.pop(k) for k in ("bomFormat", "specVersion") if k in doc}
        doc = {**head, "serialNumber": serial, **doc}
    return (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def problems(data, binary, triple, version, forbidden=()):
    """What is wrong with the SBOM bytes `data` as the SBOM of `binary` at `version` for `triple`: [] when valid.
    `forbidden`: (label, path) pairs, none of which may appear in any string, in any spelling."""
    try:
        doc = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        return [f"not JSON ({e})"]
    if not isinstance(doc, dict):
        return ["not a JSON object"]
    out = []
    every = list(strings(doc))
    for label, path in forbidden:
        if path:
            pat = path_pattern(path)
            hits = [s for s in every if pat.search(s)]
            if hits:
                out.append(f"{label} remains in {len(hits)} string(s), the first {hits[0][:120]!r}")
    hits = [s for s in every if ABSOLUTE_RE.search(s)]
    if hits:
        out.append(f"an absolute Windows path remains in {len(hits)} string(s), the first {hits[0][:120]!r}")
    comps = doc.get("components")
    if not isinstance(comps, list) or not comps:
        out.append("no components")
        comps = []
    # Every component an object with a string `type` and `name` (R397); the names only from those.
    bad = [i for i, c in enumerate(comps) if not (isinstance(c, dict) and isinstance(c.get("type"), str)
                                                  and isinstance(c.get("name"), str))]
    if bad:
        out.append(f"{len(bad)} component(s) not an object with a string type and name, the first components[{bad[0]}]")
    names = {c["name"] for i, c in enumerate(comps) if i not in bad}
    if binary == "lpk-gui" and GUI_UPDATER not in names:
        out.append(f"no component {GUI_UPDATER} (the GUI's updater feature, as built)")
    if doc.get("bomFormat") != "CycloneDX":
        out.append(f"bomFormat is {doc.get('bomFormat')!r}, not 'CycloneDX'")
    if doc.get("specVersion") != SPEC_VERSION:
        out.append(f"specVersion is {doc.get('specVersion')!r}, not {SPEC_VERSION!r}")
    if doc.get("serialNumber") != serial_number(doc):
        out.append(f"serialNumber is {doc.get('serialNumber')!r}, not its content's {serial_number(doc)!r}")
    meta = doc.get("metadata") if isinstance(doc.get("metadata"), dict) else {}
    comp = meta.get("component") if isinstance(meta.get("component"), dict) else {}
    if comp.get("name") != binary:
        out.append(f"metadata.component names {comp.get('name')!r}, not {binary!r}")
    if comp.get("version") != version:
        out.append(f"metadata.component's version is {comp.get('version')!r}, not {version!r}")
    ref = comp.get("bom-ref")
    deps = doc.get("dependencies") if isinstance(doc.get("dependencies"), list) else []
    if not ref or not any(isinstance(d, dict) and d.get("ref") == ref for d in deps):
        out.append(f"no dependencies entry for metadata.component's bom-ref {ref!r}")
    props = meta.get("properties") if isinstance(meta.get("properties"), list) else []
    got = [p.get("value") for p in props if isinstance(p, dict) and p.get("name") == TRIPLE_PROPERTY]
    if got != [triple]:
        out.append(f"metadata's {TRIPLE_PROPERTY} is {got}, not [{triple!r}]")
    return out


def forbidden_paths(root, env=None):
    """(label, path) of what may not remain in a collected SBOM: the checkout, the cargo home and the user profile."""
    env = os.environ if env is None else env
    home = env.get("USERPROFILE") or env.get("HOME")
    cargo = env.get("CARGO_HOME") or (os.path.join(home, ".cargo") if home else None)
    return [("the checkout root", root), ("the cargo home", cargo), ("the user profile", home)]


def collect(target, version, root, out, raws, forbidden=None):
    """Write the six shipped SBOMs, the checkout `root` rewritten to REMAP, to `out`; the lines to print. Raises Fail
    naming every failure."""
    if target not in TRIPLES.values():
        raise Fail(f"{target} is not a shipped target")
    if not root or not ABSOLUTE_RE.match(str(root)):
        raise Fail(f"--root must be the checkout's absolute Windows path (as `cygpath -m` prints it), not {root!r}")
    if DRIVE_ONLY_RE.fullmatch(str(root)):
        raise Fail(f"--root must be the checkout, not a whole drive: {root!r}")
    forbidden = forbidden_paths(root) if forbidden is None else forbidden
    out = Path(out)
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise Fail(f"{out} exists and is not an empty folder")
    found, errors, lines = {}, [], []
    for raw in raws:
        raw = Path(raw)
        if not raw.is_dir():
            errors.append(f"no folder {raw}")
            continue
        for f in sorted(raw.rglob("*" + SUFFIX)):
            m = RAW_RE.match(f.name)
            if not m:
                errors.append(f"{f}: not a name cargo-cyclonedx gives (<binary>_bin or _cdylib{SUFFIX})")
                continue
            b = m["bin"]
            if b in NOT_SHIPPED:
                lines.append(f"not shipped, left out: {f.relative_to(raw).as_posix()}")
            elif b in SHIPPED:
                found.setdefault(b, []).append(f)
            else:
                errors.append(f"an extra SBOM, of a binary neither shipped nor known as not shipped: {f}")
    rewritten = {}
    for b in SHIPPED:
        fs = found.get(b, [])
        if not fs:
            errors.append(f"missing: the SBOM of {b}")
        elif len(fs) > 1:
            errors.append(f"an extra SBOM: {b}'s {len(fs)} times ({', '.join(map(str, fs))})")
        else:
            try:
                rewritten[b] = rewrite(fs[0].read_bytes(), root)
            except Fail as e:
                errors.append(f"{fs[0]}: {e}")
                continue
            errors += [f"{fs[0]}: {p}" for p in problems(rewritten[b], b, target, version, forbidden)]
    if errors:
        raise Fail("; ".join(errors))
    out.mkdir(parents=True, exist_ok=True)
    for b in SHIPPED:
        data = rewritten[b]
        (out / (b + SUFFIX)).write_bytes(data)
        lines.append(f"{b}{SUFFIX}: {hashlib.sha256(data).hexdigest()} (from {found[b][0].name}, {target}, "
                     f"the checkout as {REMAP})")
    return lines


def read_folder(folder, triple, version):
    """{name: bytes} of a collected SBOM folder: exactly the six, each valid for `triple` and `version`."""
    folder = Path(folder)
    if not folder.is_dir():
        raise Fail(f"no folder {folder}")
    want = sorted(b + SUFFIX for b in SHIPPED)
    present = sorted(p.name for p in folder.iterdir())
    errors = [f"{folder}: missing {n}" for n in want if n not in present]
    errors += [f"{folder}: an extra file {n}" for n in present if n not in want]
    data = {}
    for n in want:
        if n in present:
            data[n] = (folder / n).read_bytes()
            errors += [f"{folder / n}: {p}" for p in problems(data[n], n[: -len(SUFFIX)], triple, version)]
    if errors:
        raise Fail("; ".join(errors))
    return data


def pack(version, timestamp, folders, out):
    """Write the SBOM zip from {arch: collected folder}; its path."""
    mz = _load("make_zips", "make-zips.py")
    name = zip_name(version)
    if sorted(folders) != sorted(TRIPLES):
        raise Fail(f"pack needs the folders of {sorted(TRIPLES)}")
    files = {}
    for arch, folder in folders.items():
        for n, data in read_folder(folder, TRIPLES[arch], version).items():
            files[f"{arch}/{n}"] = data
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    when = mz.zip_time(timestamp)

    def info(n, attr, kind):
        i = zipfile.ZipInfo(n, date_time=when)
        i.create_system = 0
        i.external_attr = attr
        i.compress_type = kind
        return i

    fd, tmp = tempfile.mkstemp(prefix=name + ".", suffix=".tmp", dir=out)
    os.close(fd)
    try:
        entries = {f"{a}/": None for a in TRIPLES}
        entries.update(files)
        with zipfile.ZipFile(tmp, "w", compresslevel=9) as z:
            for n in sorted(entries):
                if entries[n] is None:
                    z.writestr(info(n, mz.DIR_ATTR, zipfile.ZIP_STORED), b"")
                else:
                    z.writestr(info(n, mz.FILE_ATTR, zipfile.ZIP_DEFLATED), entries[n])
        os.replace(tmp, out / name)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return out / name


def check(path):
    """The lines to print; raises Fail naming every failure."""
    path = Path(path)
    if not path.is_file():
        raise Fail(f"no {path}")
    m = ZIP_RE.match(path.name)
    if not m:
        raise Fail(f"{path.name}: not a name litepack-<version>-sbom.zip")
    version = m["v"]
    try:
        z = zipfile.ZipFile(path)
    except zipfile.BadZipFile as e:
        raise Fail(f"{path}: not a zip ({e})")
    errors, lines = [], []
    with z:
        infos = z.infolist()
        names = [i.filename for i in infos]
        want_dirs = sorted(f"{a}/" for a in TRIPLES)
        want_files = sorted(f"{a}/{b}{SUFFIX}" for a in TRIPLES for b in SHIPPED)
        if len(set(names)) != len(names):
            errors.append("a member twice")
        errors += [f"missing: {n}" for n in want_dirs + want_files if n not in names]
        errors += [f"an extra member: {n}" for n in names if n not in want_dirs + want_files]
        if names != sorted(names):
            errors.append("the members are not sorted")
        for n in want_files:
            if n in names:
                arch, file = PurePosixPath(n).parts
                ps = problems(z.read(n), file[: -len(SUFFIX)], TRIPLES[arch], version)
                errors += [f"{n}: {p}" for p in ps]
                if not ps:
                    lines.append(f"{n}: CycloneDX {SPEC_VERSION}, {file[: -len(SUFFIX)]} {version}, {TRIPLES[arch]}")
    if errors:
        raise Fail(f"{path.name}: " + "; ".join(errors))
    return lines + [f"{path.name}: the {len(want_files)} SBOMs, six per architecture, each valid"]


def main(argv):
    if argv == ["--self-test"]:
        return self_test()
    ap = argparse.ArgumentParser(prog="e7-sboms.py", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--target", required=True)
    c.add_argument("--version", required=True)
    c.add_argument("--root", required=True, help="the checkout, as `cygpath -m` prints it")
    c.add_argument("--out", required=True)
    c.add_argument("raw", nargs="+")
    p = sub.add_parser("pack")
    p.add_argument("--version", required=True)
    p.add_argument("--timestamp", required=True, type=int)
    p.add_argument("--x64", required=True)
    p.add_argument("--arm64", required=True)
    p.add_argument("--out", required=True)
    k = sub.add_parser("check")
    k.add_argument("zip")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "collect":
            print("\n".join(collect(a.target, a.version, a.root, a.out, a.raw)))
        elif a.cmd == "pack":
            print(f"wrote {pack(a.version, a.timestamp, {'x64': a.x64, 'arm64': a.arm64}, a.out)}")
        else:
            print("\n".join(check(a.zip)))
    except Fail as e:
        print(f"e7-sboms: {e}", file=sys.stderr)
        return 1
    return 0


def fake(binary, triple, fmt="CycloneDX", spec=SPEC_VERSION, version="0.0.1", root="/lpk", components=None,
         deps=True):
    """A small SBOM shaped as cargo-cyclonedx writes it (the fields checked here), its bom-refs under `root`."""
    ref = f"path+file://{'' if root.startswith('/') else '/'}{root}/crates/{binary}#{version}"
    dep = f"path+file://{'' if root.startswith('/') else '/'}{root}/crates/lpk-proto#{version}"
    if components is None:
        components = [{"type": "library", "bom-ref": dep, "name": "lpk-proto", "version": version}]
        if binary == "lpk-gui":
            components.append({"type": "library", "bom-ref": "registry+https://github.com/rust-lang/crates.io-index"
                               "#tauri-plugin-updater@2.14.1", "name": GUI_UPDATER, "version": "2.14.1"})
    return json.dumps({
        "bomFormat": fmt, "specVersion": spec, "version": 1,
        "metadata": {"component": {"type": "application", "bom-ref": ref, "name": binary, "version": version},
                     "properties": [{"name": TRIPLE_PROPERTY, "value": triple}]},
        "components": components,
        "dependencies": [{"ref": ref, "dependsOn": [dep]}, {"ref": dep, "dependsOn": []}] if deps else [],
    }, indent=2).encode()


def self_test():
    import subprocess

    failures = []

    def ok(name, cond):
        print(f"{'ok  ' if cond else 'FAIL'} {name}")
        if not cond:
            failures.append(name)

    def raises(fn, *args, contains):
        try:
            fn(*args)
        except Fail as e:
            if contains in str(e):
                return True
            print(f"     got: {e}")
            return False
        return False

    V = "0.1.0"
    X, A = TRIPLES["x64"], TRIPLES["arm64"]
    # A checkout with a space, as on a developer machine, and the runner's profile and cargo home.
    ROOT = "D:/a/lite pack/litepack"
    FORBID = [("the checkout root", ROOT), ("the cargo home", "C:/Users/runner/.cargo"),
              ("the user profile", "C:/Users/runner")]

    def sealed(data):
        """`data` with its content's serial number, as `collect` leaves it."""
        doc = json.loads(data)
        return json.dumps({**doc, "serialNumber": serial_number(doc)}, indent=2).encode()

    def f(binary, triple=X, **kw):
        return sealed(fake(binary, triple, version=V, **kw))

    ok("the zip's name", zip_name(V) == "litepack-0.1.0-sbom.zip")
    ok("a bad version is refused", raises(zip_name, "../x", contains="unusable version"))
    ok("valid: no problems", problems(f("lpk"), "lpk", X, V) == [])
    ok("valid: the GUI with its updater", problems(f("lpk-gui"), "lpk-gui", X, V) == [])
    ok("not JSON fails", problems(b"<bom/>", "lpk", X, V)[0].startswith("not JSON"))
    # The serial number (release run 51230682779): what actions/attest v4.2.2 asks of a CycloneDX SBOM is a non-empty
    # bomFormat, serialNumber and specVersion.
    bare = fake("lpk", X, version=V)
    ok("an SBOM without a serial number fails", any(p.startswith("serialNumber is None") for p in
                                                    problems(bare, "lpk", X, V)))
    given = json.loads(rewrite(bare, ROOT))
    ok("rewrite gives it its content's, in CycloneDX's form, first with the format's two fields",
       re.fullmatch(r"urn:uuid:[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", given["serialNumber"]) is not None
       and list(given)[:3] == ["bomFormat", "specVersion", "serialNumber"])
    ok("the same content gives the same bytes, a random serial number replaced",
       rewrite(json.dumps({**json.loads(bare), "serialNumber": "urn:uuid:x"}).encode(), ROOT) == rewrite(bare, ROOT))
    ok("another architecture's SBOM has another serial number",
       json.loads(rewrite(fake("lpk", A, version=V), ROOT))["serialNumber"] != given["serialNumber"])
    changed = json.dumps({**given, "version": 2}).encode()
    ok("a serial number of other content fails", any(p.startswith("serialNumber is 'urn:uuid:") for p in
                                                     problems(changed, "lpk", X, V)))
    ok("a wrong spec version fails", problems(f("lpk", spec="1.3"), "lpk", X, V) ==
       ["specVersion is '1.3', not '1.5'"])
    ok("the other triple fails", "cdx:rustc:sbom:target:triple" in problems(f("lpk", A), "lpk", X, V)[0])
    ok("an SBOM with no components fails", problems(f("lpk", components=[]), "lpk", X, V) == ["no components"])
    ok("a GUI SBOM without the updater fails", problems(sealed(fake("lpk-gui", X, version=V, components=[
        {"type": "library", "name": "tauri", "version": "2.12.5"}])), "lpk-gui", X, V) ==
       [f"no component {GUI_UPDATER} (the GUI's updater feature, as built)"])
    ok("no dependencies entry for the binary fails", problems(f("lpk", deps=False), "lpk", X, V) ==
       ["no dependencies entry for metadata.component's bom-ref 'path+file:///lpk/crates/lpk#0.1.0'"])
    ok("another component version fails", problems(f("lpk"), "lpk", X, "0.2.0") ==
       ["metadata.component's version is '0.1.0', not '0.2.0'"])

    # The root in each spelling: separators, percent-encoding, drive case, `+` for a space, a leading `/`.
    pat = path_pattern(ROOT)
    spellings = ["D:/a/lite pack/litepack", "d:\\a\\lite pack\\litepack", "D:/a/lite%20pack/litepack",
                 "D%3A%2Fa%2Flite%20pack%2Flitepack", "D:\\a\\lite+pack\\litepack", "D:/A/LITE PACK/LITEPACK"]
    ok("path_pattern: every spelling of the root matches", all(pat.fullmatch(s) for s in spellings))
    ok("path_pattern: file:///D:/ and file://D:\\ both give file:///lpk",
       [pat.sub(REMAP, s) for s in ("file:///D:/a/lite pack/litepack/x", "file://D:\\a\\lite pack\\litepack\\x")]
       == ["file:///lpk/x", "file:///lpk\\x"])
    # R397: the encoded third slash, and a boundary after the root.
    ok("path_pattern: the encoded third slash is taken too",
       pat.sub(REMAP, "file%3A%2F%2F%2FD%3A%2Fa%2Flite%20pack%2Flitepack%2Fx") == "file%3A%2F%2F/lpk%2Fx")
    ends = ["", "/x", "\\x", "#1", "?a=1", "&b", '"', "%2Fx", "%5cx", "%23", "%3F", "%26"]
    ok("path_pattern: the root followed by the end, a separator or a delimiter is rewritten",
       all(pat.sub(REMAP, ROOT + e) == REMAP + e for e in ends))
    longer = ["path+file:///D:/a/lite pack/litepack2/crates/x#1", "D:/a/lite pack/litepack-old/x",
              "D:\\a\\lite pack\\litepack.bak", "D%3A%2Fa%2Flite%20pack%2Flitepack2"]
    ok("path_pattern: a path that only begins like the root is left unchanged",
       all(pat.sub(REMAP, s) == s for s in longer))
    ok("those still fail on their absolute path", all(
        any(p.startswith("an absolute Windows path remains") for p in problems(json.dumps(
            {**json.loads(f("lpk")), "x": s}).encode(), "lpk", X, V)) for s in longer))
    # R397: a drive letter after a percent escape is an absolute path too.
    for s in ("download_url=file%3A%2F%2FE%3A%2Fother", "file%3A%2F%2F%2FE%3A%5Cx", "a%5Ce%3a%2fx", "x%3AE:/y"):
        ok(f"ABSOLUTE_RE: {s} is an absolute path", ABSOLUTE_RE.search(s) is not None)
    ok("ABSOLUTE_RE: a registry URL is not", ABSOLUTE_RE.search(
        "registry+https://github.com/rust-lang/crates.io-index#serde@1.0.229") is None and ABSOLUTE_RE.search(
        "pkg:cargo/serde@1.0.229?download_url=https%3A%2F%2Fcrates.io%2Fapi%2Fv1") is None)
    # R397: every component an object with a string type and name.
    ok("a null component fails", problems(f("lpk", components=[None]), "lpk", X, V) ==
       ["1 component(s) not an object with a string type and name, the first components[0]"])
    ok("a component whose name is a list fails, without a crash", problems(sealed(fake("lpk-gui", X, version=V, components=[
        {"type": "library", "name": GUI_UPDATER}, {"type": "library", "name": ["x"]}])), "lpk-gui", X, V) ==
       ["1 component(s) not an object with a string type and name, the first components[1]"])
    ok("a component without a type fails", problems(f("lpk", components=[{"name": "x"}]), "lpk", X, V) ==
       ["1 component(s) not an object with a string type and name, the first components[0]"])
    ok("path_pattern: another folder does not", not pat.search("D:/a/lite pack/other"))
    raw_doc = f("lpk", root=ROOT)
    root_left = problems(raw_doc, "lpk", X, V, FORBID)
    ok("a root left in the SBOM fails", any(p.startswith("the checkout root remains in") for p in root_left) and
       any(p.startswith("an absolute Windows path remains") for p in root_left))
    doc = json.loads(raw_doc)
    doc["components"][0]["purl"] = ("pkg:cargo/lpk-proto@0.1.0?download_url=file://D:\\a\\lite%20pack\\litepack"
                                    "\\crates\\lpk-proto")
    doc["metadata"]["component"]["description"] = "built in D:/A/Lite Pack/litepack"
    planted_root = json.dumps(doc, indent=2).encode()
    out = json.loads(rewrite(planted_root, ROOT))
    ok("rewrite: the bom-ref", out["metadata"]["component"]["bom-ref"] == "path+file:///lpk/crates/lpk#0.1.0")
    ok("rewrite: the dependsOn and ref naming it", out["dependencies"][0] == {
        "ref": "path+file:///lpk/crates/lpk#0.1.0", "dependsOn": ["path+file:///lpk/crates/lpk-proto#0.1.0"]})
    ok("rewrite: the purl's backslashed, percent-encoded download_url",
       out["components"][0]["purl"] == "pkg:cargo/lpk-proto@0.1.0?download_url=file:///lpk\\crates\\lpk-proto")
    ok("rewrite: the root in another letter case", out["metadata"]["component"]["description"] == "built in /lpk")
    ok("rewrite: then valid", problems(rewrite(planted_root, ROOT), "lpk", X, V, FORBID) == [])
    ok("rewrite: not JSON fails", raises(rewrite, b"<bom/>", ROOT, contains="not JSON"))
    doc["metadata"]["component"]["description"] = "cached in C:\\Users\\runner\\.cargo\\registry"
    left = problems(rewrite(json.dumps(doc).encode(), ROOT), "lpk", X, V, FORBID)
    ok("a cargo home left fails", any(p.startswith("the cargo home remains") for p in left) and
       any(p.startswith("the user profile remains") for p in left))
    doc["metadata"]["component"]["description"] = "see E%3A%5Cother"
    ok("another absolute path left fails (percent-encoded)", any(p.startswith("an absolute Windows path") for p in
                                                                  problems(json.dumps(doc).encode(), "lpk", X, V)))
    env = {"USERPROFILE": "C:\\Users\\runner"}
    ok("forbidden_paths: the cargo home under the profile", forbidden_paths(ROOT, env) == [
        ("the checkout root", ROOT), ("the cargo home", os.path.join("C:\\Users\\runner", ".cargo")),
        ("the user profile", "C:\\Users\\runner")])

    with tempfile.TemporaryDirectory() as d:
        d = Path(d)

        def raw(name, arch, change=None):
            """A raw folder laid out as the build leaves it: the workspace's binaries, the GUI's own run, workers/,
            every bom-ref under the checkout ROOT."""
            t = TRIPLES[arch]
            r = d / name / arch
            files = {}
            for b in SHIPPED + NOT_SHIPPED:
                kind = "cdylib" if b == "lpk_shell" else "bin"
                sub = {"lpk-worker": "workers/lpk-worker", "lpk": "crates/lpk-cli"}.get(b, f"crates/{b}")
                files[f"{sub}/{b}_{kind}{SUFFIX}"] = fake(b, t, version=V, root=ROOT)
            if change:
                files = change(files)
            for n, data in files.items():
                (r / n).parent.mkdir(parents=True, exist_ok=True)
                (r / n).write_bytes(data)
            return r

        def collected(name, arch, change=None, version=V):
            out = d / name / f"sboms-{arch}"
            lines = collect(TRIPLES[arch], version, ROOT, out, [raw(name, arch, change)], FORBID)
            return out, lines

        x64, lines = collected("good", "x64")
        arm64, _ = collected("good", "arm64")
        ok("collect: the six, named <binary>.cdx.json", sorted(p.name for p in x64.iterdir()) ==
           sorted(b + SUFFIX for b in SHIPPED))
        ok("collect: the root rewritten to /lpk", json.loads((x64 / "lpk.cdx.json").read_bytes()) ==
           json.loads(f("lpk")))
        ok("collect: the unshipped ones named as left out", sum("left out" in l for l in lines) == len(NOT_SHIPPED))
        ok("collect: again into the same folder fails", raises(collect, X, V, ROOT, x64, [d / "good" / "x64"],
                                                               FORBID, contains="not an empty folder"))
        ok("collect: a relative root is refused", raises(collect, X, V, "lite-pack", d / "rel", [d / "good" / "x64"],
                                                         FORBID, contains="--root must be"))
        for drive in ("W:/", "w:\\", "W://"):
            ok(f"collect: a drive-only root {drive!r} is refused", raises(
                collect, X, V, drive, d / "drive", [d / "good" / "x64"], FORBID, contains="not a whole drive"))
        ok("collect: a bare drive 'W:' is refused", raises(collect, X, V, "W:", d / "drive", [d / "good" / "x64"],
                                                           FORBID, contains="--root must be"))

        def collect_fails(label, change, contains, arch="x64", version=V):
            name = label.replace(" ", "-").replace(":", "")
            try:
                collected(name, arch, change, version)
                ok(label, False)
            except Fail as e:
                ok(label, contains in str(e))
                if contains not in str(e):
                    print(f"     got: {e}")
            ok(label + " (nothing written)", not (d / name / f"sboms-{arch}").exists())

        def drop(name):
            return lambda fs: {n: v for n, v in fs.items() if not n.endswith(name)}

        def put(name, data):
            return lambda fs: {**fs, name: data}

        cli = f"crates/lpk-cli/lpk_bin{SUFFIX}"
        collect_fails("collect: a missing SBOM fails", drop(f"lpk-check_bin{SUFFIX}"), "missing: the SBOM of lpk-check")
        collect_fails("collect: an extra SBOM fails", put(f"crates/lpk-new/lpk-new_bin{SUFFIX}", f("lpk-new")),
                      "an extra SBOM, of a binary neither shipped nor known as not shipped")
        collect_fails("collect: a shipped SBOM twice fails", put(f"gui/crates/lpk-gui/lpk-gui_bin{SUFFIX}",
                                                                 f("lpk-gui")), "an extra SBOM: lpk-gui's 2 times")
        collect_fails("collect: a wrong bomFormat fails", put(cli, f("lpk", fmt="SPDX")),
                      "bomFormat is 'SPDX', not 'CycloneDX'")
        collect_fails("collect: a wrong component name fails", put(cli, f("lpk-cli")),
                      "metadata.component names 'lpk-cli', not 'lpk'")
        collect_fails("collect: an SBOM of the other target fails", put(cli, f("lpk", A)), TRIPLE_PROPERTY)
        collect_fails("collect: not JSON fails", put(cli, b"<bom/>"), "not JSON")
        collect_fails("collect: an SBOM with no components fails", put(cli, f("lpk", components=[])), "no components")
        collect_fails("collect: a GUI SBOM without the updater fails", put(
            f"crates/lpk-gui/lpk-gui_bin{SUFFIX}", f("lpk-gui", components=[{"name": "tauri", "version": "2.12.5"}])),
            f"no component {GUI_UPDATER}")
        collect_fails("collect: another version fails", None, "metadata.component's version is '0.1.0', not '0.2.0'",
                      version="0.2.0")
        collect_fails("collect: a name cargo-cyclonedx does not give fails", put(f"crates/x/lpk{SUFFIX}", f("lpk")),
                      "not a name cargo-cyclonedx gives")

        # pack: deterministic, the two folders, sorted; check reads it back.
        z1 = pack(V, 1_700_000_000, {"x64": x64, "arm64": arm64}, d / "out1")
        z2 = pack(V, 1_700_000_000, {"x64": x64, "arm64": arm64}, d / "out2")
        ok("pack: the name", z1.name == "litepack-0.1.0-sbom.zip")
        ok("pack: two packs are byte-identical", z1.read_bytes() == z2.read_bytes())
        ok("pack: no temporary file left", sorted(p.name for p in (d / "out1").iterdir()) == [z1.name])
        with zipfile.ZipFile(z1) as z:
            names = z.namelist()
            infos = z.infolist()
        ok("pack: the two folders and twelve SBOMs, sorted", names == sorted(names) and len(names) == 14 and
           names[:2] == ["arm64/", "arm64/lpk-check.cdx.json"] and "x64/lpk_shell.cdx.json" in names)
        mz = _load("make_zips", "make-zips.py")
        ok("pack: one timestamp and fixed attributes", all(i.date_time == mz.zip_time(1_700_000_000) and
                                                           i.create_system == 0 for i in infos))
        ok("pack: another timestamp, other bytes", pack(V, 1_800_000_000, {"x64": x64, "arm64": arm64},
                                                         d / "out3").read_bytes() != z1.read_bytes())
        ok("check: the packed zip passes", check(z1)[-1] ==
           "litepack-0.1.0-sbom.zip: the 12 SBOMs, six per architecture, each valid")
        ok("pack: the folders swapped fail (triples)", raises(pack, V, 1, {"x64": arm64, "arm64": x64},
                                                              d / "out4", contains=TRIPLE_PROPERTY))
        ok("pack: another version fails", raises(pack, "0.2.0", 1, {"x64": x64, "arm64": arm64}, d / "out6",
                                                 contains="not '0.2.0'"))
        extra = d / "extra"
        shutil.copytree(x64, extra)
        (extra / "notes.txt").write_bytes(b"x")
        ok("pack: an extra file in a folder fails", raises(pack, V, 1, {"x64": extra, "arm64": arm64},
                                                           d / "out5", contains="an extra file notes.txt"))
        ok("pack: nothing written on failure", not (d / "out5" / z1.name).exists())

        def planted(label, change, contains, name=z1.name):
            p = d / "planted" / label.replace(" ", "-").replace(":", "") / name
            p.parent.mkdir(parents=True)
            with zipfile.ZipFile(z1) as src:
                members = [(i.filename, src.read(i)) for i in src.infolist()]
            with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
                for n, data in change(members):
                    z.writestr(n, data)
            ok(label, raises(check, p, contains=contains))

        def swap(member, data):
            return lambda ms: [(n, data if n == member else v) for n, v in ms]

        planted("check: a missing SBOM fails", lambda ms: [m for m in ms if m[0] != "x64/lpk-gui.cdx.json"],
                "missing: x64/lpk-gui.cdx.json")
        planted("check: an extra SBOM fails", lambda ms: ms + [("x64/lpk-bench.cdx.json", f("lpk-bench"))],
                "an extra member: x64/lpk-bench.cdx.json")
        planted("check: a wrong bomFormat fails", swap("arm64/lpk.cdx.json", f("lpk", A, fmt="SPDX")),
                "arm64/lpk.cdx.json: bomFormat is 'SPDX'")
        planted("check: a wrong component name fails", swap("x64/lpk-check.cdx.json", f("lpk")),
                "x64/lpk-check.cdx.json: metadata.component names 'lpk'")
        planted("check: an SBOM under the other architecture fails", swap("x64/lpk.cdx.json", f("lpk", A)),
                TRIPLE_PROPERTY)
        planted("check: an SBOM with no components fails", swap("x64/lpk.cdx.json", f("lpk", components=[])),
                "x64/lpk.cdx.json: no components")
        planted("check: a GUI SBOM without the updater fails", swap("arm64/lpk-gui.cdx.json", fake(
            "lpk-gui", A, version=V, components=[{"name": "tauri"}])), f"arm64/lpk-gui.cdx.json: no component "
                f"{GUI_UPDATER}")
        planted("check: the checkout path left fails", swap("x64/lpk.cdx.json", f("lpk", root=ROOT)),
                "x64/lpk.cdx.json: an absolute Windows path remains")
        planted("check: the zip of another version fails (component versions)", lambda ms: ms,
                "metadata.component's version is '0.1.0', not '0.2.0'", name="litepack-0.2.0-sbom.zip")
        planted("check: a zip not named as the SBOM zip fails", lambda ms: ms, "not a name", name="sboms.zip")
        (d / "bad.zip").write_bytes(b"not a zip")
        ok("check: not a zip fails", raises(check, d / "bad.zip", contains="not a name"))
        (d / "litepack-0.1.0-sbom.zip").write_bytes(b"not a zip")
        ok("check: not a zip fails", raises(check, d / "litepack-0.1.0-sbom.zip", contains="not a zip"))

        # The command line: exit codes and messages.
        run = [sys.executable, "-I", __file__]
        r = subprocess.run(run + ["check", str(z1)], capture_output=True, text=True)
        ok("check: exit 0 and twelve lines", r.returncode == 0 and r.stdout.count(f"CycloneDX {SPEC_VERSION}") == 12)
        r = subprocess.run(run + ["check", str(d / "litepack-0.1.0-sbom.zip")], capture_output=True, text=True)
        ok("check: exit 1 with the message", r.returncode == 1 and "not a zip" in r.stderr and
           "Traceback" not in r.stderr)
        bad = raw("cmd", "x64", drop(f"lpk_shell_cdylib{SUFFIX}"))
        r = subprocess.run(run + ["collect", "--target", X, "--version", V, "--root", ROOT, "--out",
                                  str(d / "cmd" / "out"), str(bad)], capture_output=True, text=True)
        ok("collect: exit 1 naming the missing SBOM", r.returncode == 1 and "missing: the SBOM of lpk_shell"
           in r.stderr)
        r = subprocess.run(run + ["pack", "--version", V, "--timestamp", "1700000000", "--x64", str(x64),
                                  "--arm64", str(arm64), "--out", str(d / "cmd" / "zip")], capture_output=True,
                           text=True)
        ok("pack: exit 0, the same bytes", r.returncode == 0 and (d / "cmd" / "zip" / z1.name).read_bytes()
           == z1.read_bytes())

    if failures:
        print(f"e7-sboms: self-test FAILED: {', '.join(failures)}")
        return 1
    print("e7-sboms: self-test passed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
