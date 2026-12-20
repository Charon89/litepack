"""E7-3 part 1 (the signature check of release.yml's assemble job, wired in part 2): every PE of every release
artefact is signed, on the signed list, timestamped, and signed by the expected subject.

    python -I scripts/e7-verify-signatures.py <dir> --signed <signed.sha256> --subject <CN or DN>
        [--version <v>] [--signtool <signtool.exe>] [--sevenzip <7z.exe>]
    python -I scripts/e7-verify-signatures.py --self-test

`<dir>` is the folder of release assets that `assemble` makes. With `--version` it must hold exactly
scripts/e7-assets.py's expected names (scripts/e7-artefacts.py's `find_artefacts`); without it, every file there named
like an installer (`*_x64-setup.exe`, `*_arm64-setup.exe`) or like a portable or CLI zip is checked, which is how the
CI self-test, whose folder holds one zip, uses it. Installers go through 7-Zip and zips through zipfile, both as
scripts/e7-artefacts.py's `unpack` does (that code is reused, not copied). Every PE found by content (an `MZ` file
whose `e_lfanew` points at `PE\\0\\0`, `is_pe`), the installer's own uninstaller and the NSIS plugin DLLs included, must:
- have its SHA-256 on `--signed` (the list scripts/release-sign.ps1 writes), and
- pass `signtool verify /pa /v /tw` (exit 0, no warning), whose output must hold the line `The signature is
  timestamped:` (a signature without a timestamp stops validating when its certificate expires), and
- carry a signing certificate whose subject is the expected one: signtool prints only the common name, as
  `Issued to: <CN>` of the last certificate under `Signing Certificate Chain:`, so `--subject` is compared by its `CN=`
  value (a full DN such as `CN=LitePack Test, O=...` is accepted, its CN is taken).
The installer itself is a PE and is checked the same way. One line per PE; every failure is printed and the exit is 1.

`--self-test` runs on any machine with recorded signtool outputs (a pass, no timestamp, a wrong subject, an untrusted
root) and the pure-Python parts; it needs neither signtool nor 7-Zip.
"""

import argparse
import hashlib
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load(name, file):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


art = _load("e7_artefacts", "e7-artefacts.py")
Fail = art.Fail

CHAIN_HEADER = "Signing Certificate Chain:"
TIMESTAMPED = "The signature is timestamped:"
ISSUED_TO = re.compile(r"^\s+Issued to:\s*(.*?)\s*$")
COUNT = re.compile(r"^Number of (warnings|errors):\s*(\d+)\s*$")


def cn_of(subject):
    """The common name of an expected subject: the value after `CN=` of a DN, else the text itself."""
    m = re.search(r"(?:^|,)\s*CN=([^,]+)", subject)
    return (m.group(1) if m else subject).strip()


def parse_verify(text, rc):
    """(problems, subject) from `signtool verify /pa /v /tw` output and exit code. `subject` is the signing
    certificate's common name (the last `Issued to:` under the signing chain), or None."""
    problems = []
    lines = [l.rstrip("\r") for l in text.splitlines()]
    subject, in_chain = None, False
    for l in lines:
        if l.strip() == CHAIN_HEADER:
            in_chain = True
            continue
        if in_chain:
            m = ISSUED_TO.match(l)
            if m:
                subject = m.group(1)
            elif l.strip() and not l[0].isspace():
                in_chain = False
    errs = []
    for i, l in enumerate(lines):
        if l.lstrip().startswith(("SignTool Error:", "Error information:")):
            # signtool wraps a long message onto a tab-indented line.
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            errs.append(l.strip() + (" " + nxt.strip() if nxt.startswith("\t") else ""))
    if rc != 0:
        problems.append(f"signtool exited {rc}" + (f": {errs[0]}" if errs else ""))
    for l in lines:
        m = COUNT.match(l)
        if m and int(m.group(2)) > 0:
            problems.append(f"signtool reports {m.group(2)} {m.group(1)}")
    if not any(l.strip().startswith(TIMESTAMPED) for l in lines):
        problems.append("the signature is not timestamped (no 'The signature is timestamped:' line)")
    return problems, subject


def run_signtool(exe, path):
    r = subprocess.run([exe, "verify", "/pa", "/v", "/tw", str(path)], capture_output=True)
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")


def find_signtool(given):
    if given:
        if not Path(given).is_file():
            raise Fail(f"no signtool at {given}")
        return str(given)
    found = shutil.which("signtool")
    if found:
        return found
    root = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Windows Kits" / "10" / "bin"
    best = None
    if root.is_dir():
        for d in root.iterdir():
            m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)\.(\d+)", d.name)
            exe = d / "x64" / "signtool.exe"
            if m and exe.is_file() and (best is None or tuple(map(int, m.groups())) > best[0]):
                best = (tuple(map(int, m.groups())), str(exe))
    if best is None:
        raise Fail("no signtool.exe found (pass --signtool)")
    return best[1]


def sha256_file(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def discover(folder):
    """(path, arch, kind) of every installer and zip in `folder`, without the strict layout of find_artefacts."""
    out = []
    for p in sorted(Path(folder).iterdir()):
        m = art.INSTALLER_RE.match(p.name)
        if m:
            out.append((p, m["arch"], "installer"))
            continue
        m = art.ZIP_RE.match(p.name)
        if m:
            out.append((p, m["arch"], m["kind"]))
    return out


def check(artefacts, signed, subject, verify, work):
    """(lines, errors) over unpacked artefacts. `verify(path)` returns (rc, text) of signtool for one file."""
    lines, errors, cache = [], [], {}
    want = cn_of(subject)
    n = 0
    candidates = []
    for a in artefacts:
        candidates.append((a.name, a.name, a.path))  # the installer is a PE too; a zip is not
        for rel, f in a.files:
            candidates.append((a.name, rel, f))
    for aname, rel, f in candidates:
        if not art.is_pe(f):
            continue
        n += 1
        label = aname if rel == aname else f"{aname}: {rel}"
        h = sha256_file(f)
        problems = []
        if h not in signed:
            problems.append("not on the signed list")
        if h not in cache:
            copy = Path(work) / f"pe{n:05d}" / Path(rel.replace("\\", "/")).name
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, copy)
            rc, text = verify(copy)
            cache[h] = parse_verify(text, rc)
        vproblems, got = cache[h]
        problems += vproblems
        if got is None:
            problems.append("no signing certificate in signtool's output")
        elif got != want:
            problems.append(f"signed by {got!r}, expected {want!r}")
        if problems:
            errors += [f"{label} ({h}): {p}" for p in problems]
        else:
            lines.append(f"{label}: signed by {got}, timestamped, on the signed list, sha256 {h}")
    if n == 0:
        errors.append("no PE found in any artefact")
    lines.append(f"{n} PEs checked")
    return lines, errors


def read_signed(path):
    return {h for h, _ in art.read_sums(path)}


def report(lines, errors):
    for l in lines:
        print(l)
    for e in errors:
        print(f"error: {e}", file=sys.stderr)
    if errors:
        print(f"e7-verify-signatures: {len(errors)} failures", file=sys.stderr)
        return 1
    print("e7-verify-signatures: passed")
    return 0


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("dir", nargs="?")
    ap.add_argument("--signed")
    ap.add_argument("--subject")
    ap.add_argument("--version")
    ap.add_argument("--signtool")
    ap.add_argument("--sevenzip")
    a = ap.parse_args(argv)
    if a.self_test:
        return self_test()
    if not (a.dir and a.signed and a.subject):
        ap.error("a folder, --signed and --subject (or --self-test)")
    try:
        signed = read_signed(a.signed)
        exe = find_signtool(a.signtool)
        with tempfile.TemporaryDirectory() as work:
            work = Path(work)
            found = art.find_artefacts(a.dir, a.version) if a.version else discover(a.dir)
            if not found:
                raise Fail(f"no installer or zip in {a.dir}")
            arts = [art.unpack(p, arch, kind, work / "unpacked" / f"{arch}-{kind}-{i}", a.sevenzip)
                    for i, (p, arch, kind) in enumerate(found)]
            return report(*check(arts, signed, a.subject, lambda p: run_signtool(exe, p), work / "verify"))
    except (Fail, OSError, zipfile.BadZipFile) as e:
        print(f"e7-verify-signatures: {e}", file=sys.stderr)
        return 1


# Recorded `signtool verify /pa /v /tw` outputs (Windows SDK 10.0.26100; the wording is pinned from the CI run of
# the self-test job, which prints the real output of every case).
GOOD = """Verifying: D:\\a\\_temp\\signing\\in\\alpha.exe

Signature Index: 0 (Primary Signature)
Hash of file (sha256): 1D717DC656B4347B62AC5D444889A8F50CE556CD3D31550089B71C10E0726B4F

Signing Certificate Chain:
    Issued to: LitePack Test
    Issued by: LitePack Test
    Expires:   Tue Dec 22 05:21:12 2026
    SHA1 hash: 424FF9EFA7FE771B948425D10908EC1ADFCD6375

The signature is timestamped: Sun Dec 20 05:21:25 2026
Timestamp Verified by:
    Issued to: Microsoft Identity Verification Root Certificate Authority 2020
    Issued by: Microsoft Identity Verification Root Certificate Authority 2020
    Expires:   Sun Apr 16 18:44:40 2045
    SHA1 hash: F40042E2E5F7E8EF8189FED15519AECE42C3BFA2

        Issued to: Microsoft Public RSA Timestamping CA 2020
        Issued by: Microsoft Identity Verification Root Certificate Authority 2020

            Issued to: Microsoft Public RSA Time Stamping Authority
            Issued by: Microsoft Public RSA Timestamping CA 2020

Successfully verified: D:\\a\\_temp\\signing\\in\\alpha.exe

Number of files successfully Verified: 1
Number of warnings: 0
Number of errors: 0
"""
NO_TIMESTAMP = """Verifying: D:\\a\\_temp\\signing\\in\\nostamp.exe

Signature Index: 0 (Primary Signature)
Hash of file (sha256): 294FE0DAB470E4A7E0445084F683B72D8AF47C5FD6351E19E28278EA92384A31

Signing Certificate Chain:
    Issued to: LitePack Test
    Issued by: LitePack Test
    Expires:   Tue Dec 22 05:21:12 2026
    SHA1 hash: 424FF9EFA7FE771B948425D10908EC1ADFCD6375

File is not timestamped.

Successfully verified: D:\\a\\_temp\\signing\\in\\nostamp.exe

Number of files successfully Verified: 1
Number of warnings: 1
Number of errors: 0

SignTool Warning: File is not timestamped: D:\\a\\_temp\\signing\\in\\nostamp.exe
"""
UNTRUSTED = """Verifying: D:\\a\\_temp\\signing\\in\\untrusted.exe

Signature Index: 0 (Primary Signature)
Hash of file (sha256): 1631E7E16D57989FAF5AD1E6FEC2C62C95571A934284F6A3262F97B3C925F0A7

Signing Certificate Chain:
    Issued to: LitePack Untrusted
    Issued by: LitePack Untrusted
    Expires:   Tue Dec 22 05:37:43 2026
    SHA1 hash: F1D7F67B2700E191C4B805C3D86223ED174A4ED2

The signature is timestamped: Sun Dec 20 05:37:42 2026
Timestamp Verified by:
    Issued to: Microsoft Identity Verification Root Certificate Authority 2020
    Issued by: Microsoft Identity Verification Root Certificate Authority 2020

SignTool Error: A certificate chain processed, but terminated in a root
\tcertificate which is not trusted by the trust provider.

Number of files successfully Verified: 0
Number of warnings: 0
Number of errors: 1
"""


def self_test():
    failures = []

    def ok(name, cond):
        print(f"{'ok  ' if cond else 'FAIL'} {name}")
        if not cond:
            failures.append(name)

    p, s = parse_verify(GOOD, 0)
    ok("parse: a good signature has no problem, subject is the leaf's CN", p == [] and s == "LitePack Test")
    p, s = parse_verify(GOOD.replace("Issued to: LitePack Test", "Issued to: Other Co", 1), 0)
    ok("parse: the timestamp chain's names are not the subject", s == "Other Co")
    p, s = parse_verify(NO_TIMESTAMP, 2)
    ok("parse: no timestamp fails (exit 2, a warning, no timestamped line)",
       any("exited 2" in x for x in p) and any("warnings" in x for x in p) and any("not timestamped" in x for x in p))
    p, s = parse_verify(UNTRUSTED, 1)
    ok("parse: an untrusted root fails with signtool's whole message, its subject still read",
       any("exited 1: SignTool Error: A certificate chain processed, but terminated in a root certificate which is "
           "not trusted by the trust provider." in x for x in p) and s == "LitePack Untrusted"
       and not any("not timestamped" in x for x in p))
    p, s = parse_verify("SignTool Error: No signature found.\n\nNumber of errors: 1\n", 1)
    ok("parse: an unsigned file has no subject", s is None and any("exited 1" in x for x in p))
    ok("cn_of: a DN and a bare CN", cn_of("CN=LitePack Test, O=Acme, C=US") == "LitePack Test"
       and cn_of("LitePack Test") == "LitePack Test" and cn_of("O=Acme, CN=Big, Inc") == "Big")

    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        pe = art.pesec.fake_pe([".text", ".rdata"])
        files = {n: pe + n.encode() for n in ("a.exe", "b.exe", "c.dll")}
        hashes = {n: hashlib.sha256(b).hexdigest() for n, b in files.items()}
        out = {}

        def make(label, members):
            z = d / f"{label}-0.1.0-windows-x64-cli.zip"
            with zipfile.ZipFile(z, "w") as zf:
                for n, b in members.items():
                    zf.writestr(n, b)
            a = art.unpack(z, "x64", "cli", d / "u" / label)
            return [a]

        by_hash = {hashes["a.exe"]: (0, GOOD), hashes["b.exe"]: (0, GOOD)}

        def verify(path):
            return by_hash.get(sha256_file(path), (1, "SignTool Error: No signature found.\n"))

        full = {"LitePack/a.exe": files["a.exe"], "LitePack/b.exe": files["b.exe"], "LitePack/readme.txt": b"hi"}
        signed = {hashes["a.exe"], hashes["b.exe"]}
        lines, errors = check(make("good", full), signed, "CN=LitePack Test", verify, d / "w1")
        ok("check: signed PEs pass, a text file is not a PE", errors == [] and lines[-1] == "2 PEs checked")
        lines, errors = check(make("unsigned", {**full, "LitePack/c.dll": files["c.dll"]}), signed,
                              "CN=LitePack Test", verify, d / "w2")
        ok("check: an unsigned PE fails (not on the list, signtool refuses)",
           any("c.dll" in e and "not on the signed list" in e for e in errors) and any("No signature" in e for e in errors))
        lines, errors = check(make("notlisted", full), {hashes["a.exe"]}, "CN=LitePack Test", verify, d / "w3")
        ok("check: a signed PE missing from the list fails", len(errors) == 1 and "b.exe" in errors[0])
        by_hash[hashes["b.exe"]] = (2, NO_TIMESTAMP)
        lines, errors = check(make("nots", full), signed, "CN=LitePack Test", verify, d / "w4")
        ok("check: a PE without a timestamp fails", any("b.exe" in e and "not timestamped" in e for e in errors))
        by_hash[hashes["b.exe"]] = (0, GOOD)
        lines, errors = check(make("subject", full), signed, "CN=Someone Else", verify, d / "w5")
        ok("check: the wrong subject fails", sum("expected 'Someone Else'" in e for e in errors) == 2)
        lines, errors = check([], signed, "CN=LitePack Test", verify, d / "w6")
        ok("check: nothing to check fails", errors == ["no PE found in any artefact"] or "no PE" in errors[0])

        folder = d / "assets"
        folder.mkdir()
        (folder / "litepack-0.1.0-windows-x64-cli.zip").write_bytes(b"")
        (folder / "LitePack_0.1.0_arm64-setup.exe").write_bytes(b"")
        (folder / "notes.txt").write_bytes(b"")
        ok("discover: installers and zips only", sorted((p.name, k) for p, _, k in discover(folder)) ==
           sorted([("LitePack_0.1.0_arm64-setup.exe", "installer"), ("litepack-0.1.0-windows-x64-cli.zip", "cli")]))
        sf = d / "signed.sha256"
        sf.write_text(f"{hashes['a.exe']} *a.exe\n{hashes['b.exe']}  b.exe\n", encoding="ascii")
        ok("read_signed: both line forms", read_signed(sf) == signed)

    if failures:
        print(f"{len(failures)} self-test failures: {failures}", file=sys.stderr)
        return 1
    print("e7-verify-signatures self-test: all passed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
