"""E7-3 (the signature check of release.yml's assemble job, wired in part 2): every PE of every release artefact is
signed, on the signed list, timestamped, and signed by the pinned identity; no archive hides inside an asset.

    python -I scripts/e7-verify-signatures.py <dir> --signed <signed.sha256> [--identity <json>] [--subject <DN>]
        [--issuer <DN>] [--eku <OID>] [--allow-nested <sha256> ...] [--allow-file <name> ...] [--allow-unpinned] [--version <v>] [--signtool <exe>] [--sevenzip <exe>]
    python -I scripts/e7-verify-signatures.py leaf <signed PE> --identity <json> --mode rehearsal|release
    python -I scripts/e7-verify-signatures.py reconcile --signed <f> --ledger <label>=<f> ... --inputs <f> ...
        --asset <arch>=<installer> ... [--uninstaller <arch>=<sha256> ...]
    python -I scripts/e7-verify-signatures.py uninstaller-check <file> [--stub <NSIS stub>]
    python -I scripts/e7-verify-signatures.py --self-test

`<dir>` is the folder of release assets that `assemble` makes. With `--version` it must hold exactly
scripts/e7-assets.py's expected names (scripts/e7-artefacts.py's `find_artefacts`); without it, every file there named
like an installer (`*_x64-setup.exe`, `*_arm64-setup.exe`) or like a portable or CLI zip is checked, which is how the
CI self-test, whose folder holds one zip, uses it. Installers go through 7-Zip and zips through zipfile, both as
scripts/e7-artefacts.py's `unpack` does (that code is reused, not copied). Every PE found by content (an `MZ` file
whose `e_lfanew` points at `PE\\0\\0`, `is_pe`), the installer's own uninstaller and the NSIS plugin DLLs included, must:
- have its SHA-256 on `--signed` (the list scripts/release-sign.ps1 writes), and
- pass `signtool verify /pa /v /tw /all` (exit 0, no warning, exactly one signature block, a `Hash of file (sha256):`
  line, and the line `The signature is timestamped:`; a signature without a timestamp stops validating when its
  certificate expires), and
- carry a signing certificate whose full Subject DN equals the pinned one (compared as DNs, RDNs in order), whose
  Issuer equals the pinned issuing CA's DN and whose EKUs hold the pinned OID, both when pinned. Subject, Issuer and
  EKUs come from Windows' own reading of the signature (`Get-AuthenticodeSignature` in PowerShell 7 or Windows PowerShell), not from signtool's text, which
  prints a common name only. The pins are `--identity` (a JSON file: scripts/signing-identity.json, whose empty
  issuer and eku are placeholders the controller fills after the first rehearsal) and the flags. All three are
  mandatory: an empty issuer or eku fails unless `--allow-unpinned` is given (the rehearsal's first run only); the
  subject has no such relaxation.
- every member is classified (closed classification): a PE, one of KNOWN_FILES (the notices, the `portable` marker,
  the script 7-Zip shows in an NSIS installer) or a name given with `--allow-file`; anything else fails.
The installer itself is a PE and is checked the same way. A member that is itself an archive or installer (zip,
msix and appx, also with junk in front, tar, 7z, cab, OLE/msi, rar, gzip, bzip2, xz, lzma, zstd, wim, iso, an NSIS installer that is not an uninstaller) fails unless its SHA-256 is
named by `--allow-nested`; an allowed one gets `signtool verify /pa` like a PE and is unpacked and checked in turn
(three levels at most). One line per PE; every failure is printed and the exit is 1.

`leaf` (E7-3 part 2b-2, early in the `sign` job): prints the signing certificate's subject, issuer, EKUs, built chain and
embedded certificates (hashes), then compares them with the identity's pins (subject; issuer or `issuer_pattern`; the
closed EKU set; `root_sha256`: release, the chain must END in it; rehearsal, it must be among the chain's or embedded
certificates) and refuses the committed test root outside a rehearsal. No signtool, no trust: it reads the certificate
only, so a wrong production pin fails before any installer is bundled. The identity files may also pin `root_sha256` and
`issuer_pattern`; `check` then says `pinned root on N of M PEs` and fails at 0 (N3). `--mode selftest` refuses
`--identity` and requires a self-issued leaf; release.yml may not name it (e7-preflight.py).

`reconcile` (for `assemble`): every signature the signer made is accounted for. `--ledger label=file` names the
signer's ledgers (`kind<TAB>pre<TAB>post<TAB>path`); a label `x64` or `arm64` is that architecture's bundle window and
must hold exactly one installer and one uninstaller line, any other label (say `listed`) none. Every `listed` entry's
pre-hash must be on one of the `--inputs` lists (the unsigned and signable lists); every post-hash must be on `--signed`
and every `--signed` entry must be some ledger line's post-hash (a surplus either way fails); each architecture's
installer post-hash must equal the SHA-256 of that architecture's `--asset`, and the uninstaller post-hash must equal
the uninstaller inside the installer when `--uninstaller <arch>=<sha256>` gives it (the caller unpacks the installer;
whether 7-Zip hands back the signed uninstaller byte for byte is not established, see docs/RELEASING.md).

`uninstaller-check`: what the signer asks before it signs an NSIS uninstaller during the bundle: an x86 PE whose
own NSIS first header (on a 512-byte boundary, at 0x200 or later) carries FH_FLAGS_UNINSTALL and whose stub is a PE;
with `--stub`, also e7-artefacts.py's `uninstaller_check` against that stub (whether the NSIS `Stubs` files carry a
first header is not established; the signer passes one only when told to).

`--self-test` runs on any machine with recorded signtool outputs and the pure-Python parts; it needs neither signtool
nor 7-Zip nor PowerShell.
"""

import argparse
import collections
import hashlib
import importlib.util
import json
import os
import re
import base64
import shutil
import subprocess
import sys
import tarfile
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
testroot = _load("e7_test_root", "e7-test-root.py")
Fail = art.Fail

CHAIN_HEADER = "Signing Certificate Chain:"
TIMESTAMPED = "The signature is timestamped:"
DIGEST_LINE = re.compile(r"^Hash of file \(sha256\):\s*[0-9A-Fa-f]{64}\s*$")
SIGNATURE_BLOCK = re.compile(r"^Signature Index:\s*\d+")
ISSUED_TO = re.compile(r"^\s+Issued to:\s*(.*?)\s*$")
COUNT = re.compile(r"^Number of (warnings|errors):\s*(\d+)\s*$")
MAX_DEPTH = 3
MAGICS = (
    (b"PK\x03\x04", "zip/msix/appx"), (b"PK\x05\x06", "zip"), (b"7z\xbc\xaf\x27\x1c", "7z"), (b"MSCF", "cab"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "OLE/msi"), (b"Rar!\x1a\x07", "rar"), (b"\x1f\x8b", "gzip"),
    (b"\xfd7zXZ\x00", "xz"), (b"BZh", "bzip2"), (b"\x28\xb5\x2f\xfd", "zstd"), (b"MSWIM\x00\x00\x00", "wim"),
    (b"\x5d\x00\x00\x80\x00", "lzma"),
)
# The non-PE files an artefact may hold, compared by lower-case base name: the notices, the README, the portable marker and the
# script 7-Zip shows inside an NSIS installer. Anything else that is not a PE fails as unclassified (closed
# classification, as e7-artefacts.py's `classify` does for PEs); `--allow-file` adds names.
KNOWN_FILES = frozenset({"third-party-notices", "license-apache", "license-mit", "portable", "readme.txt",
                          "[nsis].nsi"})
X86 = 0x14C


def split_dn(dn):
    """The RDNs of a DN, split at commas outside quotes and not escaped, each stripped."""
    out, cur, quoted, esc = [], [], False, False
    for ch in dn:
        if esc:
            cur.append(ch)
            esc = False
        elif ch == "\\":
            cur.append(ch)
            esc = True
        elif ch == '"':
            cur.append(ch)
            quoted = not quoted
        elif ch == "," and not quoted:
            out.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    out.append("".join(cur).strip())
    return [r for r in out if r]


def norm_dn(dn):
    """A DN as compared: its RDNs, in order, joined by ', ' (whitespace after commas does not matter, order does)."""
    return ", ".join(split_dn(dn or ""))


def parse_verify(text, rc):
    """(problems, subject) from `signtool verify /pa /v /tw /all` output and exit code. `subject` is the signing
    certificate's common name as signtool prints it (the last `Issued to:` under the signing chain), or None; it is
    only for messages, the identity comes from Windows (`cert_info`)."""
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
    blocks = sum(1 for l in lines if SIGNATURE_BLOCK.match(l))
    if blocks != 1:
        problems.append(f"{blocks} signature blocks, expected exactly one")
    if not any(DIGEST_LINE.match(l.strip()) for l in lines):
        problems.append("no 'Hash of file (sha256):' line: the digest algorithm is not SHA256")
    if not any(l.strip().startswith(TIMESTAMPED) for l in lines):
        problems.append("the signature is not timestamped (no 'The signature is timestamped:' line)")
    return problems, subject


def run_signtool(exe, path):
    r = subprocess.run([exe, "verify", "/pa", "/v", "/tw", "/all", str(path)], capture_output=True)
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")


CERT_SCRIPT = (
    "$s = Get-AuthenticodeSignature -LiteralPath $env:LPK_VERIFY_FILE; $c = $s.SignerCertificate; $chain = @(); $selfsigned = $false; "
    "if ($c) { $ch = New-Object System.Security.Cryptography.X509Certificates.X509Chain; "
    "$ch.ChainPolicy.RevocationMode = 'NoCheck'; "
    "foreach ($b in ($env:LPK_VERIFY_EXTRA -split ';' | Where-Object { $_ })) { "
    "[void]$ch.ChainPolicy.ExtraStore.Add((New-Object System.Security.Cryptography.X509Certificates.X509Certificate2 -ArgumentList (,[Convert]::FromBase64String($b)))) }; "
    "[void]$ch.Build($c); $top = $ch.ChainElements[$ch.ChainElements.Count - 1].Certificate; "
    "$selfsigned = ($ch.ChainElements.Count -ge 2 -and $top.Subject -eq $top.Issuer); "
    "$sha = [System.Security.Cryptography.SHA256]::Create(); "
    "$chain = @($ch.ChainElements | ForEach-Object { ([BitConverter]::ToString($sha.ComputeHash($_.Certificate.RawData)) -replace '-', '').ToLowerInvariant() }) }; "
    "[pscustomobject]@{ Status = $s.Status.ToString(); "
    "Subject = $(if ($c) { $c.Subject } else { $null }); Issuer = $(if ($c) { $c.Issuer } else { $null }); "
    "Eku = @($(if ($c) { $c.EnhancedKeyUsageList | ForEach-Object { $_.ObjectId } })); "
    "Chain = @($chain); RootSelfSigned = [bool]$selfsigned } | ConvertTo-Json -Compress"
)


def embedded_certs(path):
    """The DER certificates of the file's own certificate table (PKCS#7 `certificates`: the chain Authenticode embeds,
    the root included; scripts/e7-test-root.py reads the same place). [] for a file with no signature."""
    try:
        data = Path(path).read_bytes()
        return list(testroot.certificates(testroot.security_blob(data)))
    except SystemExit:
        return []


def cert_info(path):
    """{'Subject', 'Issuer', 'Eku': [OID]} of the file's signing certificate, read by Windows PowerShell's
    Get-AuthenticodeSignature (the file's path travels in the environment, never in the command)."""
    ps = shutil.which("pwsh") or shutil.which("powershell")
    if not ps:
        raise Fail("no PowerShell to read the signing certificate with")
    embedded = embedded_certs(path)
    env = dict(os.environ, LPK_VERIFY_FILE=str(path),
               LPK_VERIFY_EXTRA=";".join(base64.b64encode(c).decode("ascii") for c in embedded))
    if Path(ps).stem.lower() == "powershell":
        env.pop("PSModulePath", None)  # a parent pwsh 7's module path breaks Windows PowerShell's Security module
    r = subprocess.run([ps, "-NoProfile", "-NonInteractive", "-Command", CERT_SCRIPT], capture_output=True, env=env)
    if r.returncode != 0:
        raise Fail(f"reading the certificate of {Path(path).name} failed: {r.stderr.decode('utf-8', 'replace').strip()}")
    info = json.loads(r.stdout.decode("utf-8", "replace"))
    eku = info.get("Eku")
    info["Eku"] = [eku] if isinstance(eku, str) else list(eku or [])
    chain = info.get("Chain")
    info["Chain"] = [chain] if isinstance(chain, str) else list(chain or [])
    info["Embedded"] = [hashlib.sha256(c).hexdigest() for c in embedded]
    info["RootSelfSigned"] = bool(info.get("RootSelfSigned"))
    return info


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


def archive_kind(path):
    """What archive or installer a file is by its magic (None if none): zip and msix/appx, 7z, cab, OLE (msi), rar,
    gzip, xz, and a PE that carries an NSIS first header without the uninstaller flag (an NSIS installer)."""
    data = Path(path).read_bytes()
    for magic, name in MAGICS:
        if data.startswith(magic):
            return name
    if data[0x8001:0x8006] == b"CD001":
        return "iso"
    # Not by magic at offset 0: a zip with junk in front or an SFX (its end record is found from the end), a tar.
    if zipfile.is_zipfile(path):
        return "zip (end record found, not at offset 0)"
    # A tar that cannot be read is an error for the caller (OSError propagates), not "not a tar".
    try:
        if tarfile.is_tarfile(path):
            return "tar"
    except tarfile.TarError:
        pass
    if art.is_pe(path):
        s = art.nsis_first_header(data)
        if s is not None and not art.u32(data, s) & art.FH_FLAGS_UNINSTALL:
            return "NSIS installer"
    return None


def pinned_ekus(identity):
    """The closed set of EKU OIDs an identity pins: `ekus` (a list), or the older single `eku` string."""
    out = [str(x).strip() for x in (identity.get("ekus") or []) if str(x).strip()]
    one = (identity.get("eku") or "").strip()
    if one and one not in out:
        out.append(one)
    return set(out)


ROOT_RE = re.compile(r"[0-9a-f]{64}")


def identity_problems(info, identity, root_at_end=False):
    """([problems], pinned root found?) of one signing certificate against an identity ({'subject', 'issuer' and/or
    'issuer_pattern', 'ekus', 'root_sha256'}; an empty pin is not compared). The issuer pattern is a regular expression
    that must match the whole normalised issuer DN (Microsoft rotates its numbered intermediates, so production pins
    the pattern and the root). `root_sha256`: with `root_at_end` the built chain must END in that certificate (release),
    otherwise it must be among the chain's or the embedded certificates (the rehearsal's untrusted test root)."""
    problems = []
    want = norm_dn(identity.get("subject", ""))
    want_issuer = norm_dn(identity.get("issuer", ""))
    pattern = identity.get("issuer_pattern") or ""
    want_ekus = pinned_ekus(identity)
    pin_root = (identity.get("root_sha256") or "").strip().lower()
    if norm_dn(info.get("Subject")) != want:
        problems.append(f"signed by {info.get('Subject')!r}, expected {identity.get('subject')!r}")
    if want_issuer and norm_dn(info.get("Issuer")) != want_issuer:
        problems.append(f"issued by {info.get('Issuer')!r}, expected {identity.get('issuer')!r}")
    if pattern and not re.fullmatch(pattern, norm_dn(info.get("Issuer"))):
        problems.append(f"issued by {info.get('Issuer')!r}, which does not match the pinned issuer pattern {pattern!r}")
    got_ekus = set(info.get("Eku") or [])
    if want_ekus and got_ekus != want_ekus:
        problems.append(f"the certificate's EKUs differ from the pinned set: missing {sorted(want_ekus - got_ekus)}, "
                        f"extra {sorted(got_ekus - want_ekus)}")
    rooted = False
    if pin_root:
        chain = [c.lower() for c in (info.get("Chain") or [])]
        found = set(chain) | {c.lower() for c in (info.get("Embedded") or [])}
        rooted = bool(chain) and chain[-1] == pin_root if root_at_end else pin_root in found
        if not rooted:
            problems.append(f"the pinned root {pin_root} is "
                            + ("not the end of its built chain" if root_at_end else "in neither its chain nor its embedded certificates"))
    return problems, rooted


def check(artefacts, signed, identity, verify, certinfo, work, allow=frozenset(), sevenzip=None, allow_unpinned=False,
          extra_files=None, refuse_roots=frozenset(), require_roots=frozenset(), require_selfsigned=False,
          mode=None, require_selfissued=False):
    """(lines, errors) over unpacked artefacts. `verify(path)` returns (rc, text) of signtool for one file,
    `certinfo(path)` the certificate's {'Subject', 'Issuer', 'Eku', 'Chain'}; `identity` is {'subject', 'issuer',
    'ekus'} (issuer and ekus may be empty: unpinned; the leaf's EKUs must equal the pinned set exactly); `allow` is the
    set of SHA-256 of nested archives that may exist; `signed` is a set of SHA-256 or {arch: set} (an artefact's PEs
    must be on its own architecture's list); `extra_files` is {base name: SHA-256} of non-PE files that may exist (a
    name passes only with that content); `refuse_roots` is the SHA-256 of certificates that neither the built chain
    nor the file's own embedded certificates may contain; `require_roots` must be found on EVERY signed PE, in the
    chain or the embedded set (the rehearsal's positive control: it proves the detection sees the test root);
    `require_selfsigned`: the built chain must end in a self-signed certificate (a partial chain fails; a lone
    self-signed leaf is not a chain: the script needs two elements); `mode` rehearsal or release requires the identity
    to pin `root_sha256` (release: the built chain must end in it) and the output says `pinned root on N of M PEs`;
    `require_selfissued` (the CI self-test): the leaf's Subject equals its Issuer."""
    lines, errors, cache = [], [], {}
    extra_files = dict(extra_files or {})
    refuse_roots = {r.lower() for r in refuse_roots}
    require_roots = {r.lower() for r in require_roots}
    archs = {a.name: a.arch for a in artefacts}
    want = norm_dn(identity.get("subject", ""))
    if not want:
        return lines, ["the expected subject is not set (placeholder): pin it in scripts/signing-identity.json"]
    want_issuer = norm_dn(identity.get("issuer", ""))
    want_ekus = pinned_ekus(identity)
    pin_root = (identity.get("root_sha256") or "").strip().lower()
    if pin_root and not ROOT_RE.fullmatch(pin_root):
        return lines, [f"root_sha256 {pin_root!r} is not 64 hex digits"]
    if mode in ("rehearsal", "release") and not pin_root:
        return lines, [f"the {mode} identity pins no root_sha256 (the SHA-256 of the root the leaf must chain to)"]
    if identity.get("issuer_pattern"):
        try:
            re.compile(identity["issuer_pattern"])
        except re.error as e:
            return lines, [f"issuer_pattern is not a regular expression: {e}"]
    rooted = 0
    for what, v in (("issuer", want_issuer or identity.get("issuer_pattern")), ("eku", want_ekus)):
        if not v and not allow_unpinned:
            return lines, [f"the expected {what} is not pinned: fill scripts/signing-identity.json (for the EKUs: the "
                           f"leaf's full EKU list, which assemble prints before it verifies: the code signing OID "
                           f"1.3.6.1.5.5.7.3.3, 1.3.6.1.4.1.311.97.1.0 and the profile's own 1.3.6.1.4.1.311.97.* OID), "
                           f"or pass --allow-unpinned (the rehearsal's first run only; the subject is always required)"]
        if not v:
            lines.append(f"note: the expected {what} is not pinned (--allow-unpinned), only the subject is compared")
    known = KNOWN_FILES
    extra = {k.lower(): v.lower() for k, v in extra_files.items()}
    n = 0
    seen_allowed = set()
    # (artefact name, member label, file, depth, is the artefact itself?)
    work_list = []
    kinds = {a.name: a.kind for a in artefacts}
    for a in artefacts:
        work_list.append((a.name, a.name, a.path, 0, True))  # the installer is a PE too; a zip is not
        work_list += [(a.name, rel, f, 0, False) for rel, f in a.files]
    while work_list:
        aname, rel, f, depth, is_art = work_list.pop(0)
        label = aname if rel == aname else f"{aname}: {rel}"
        is_pe = art.is_pe(f)
        h = sha256_file(f)
        try:
            nested = None if is_art else archive_kind(f)
        except OSError as e:
            errors.append(f"{label} ({h}): read error while looking for an archive: {e}")
            continue
        if nested and h not in allow:
            errors.append(f"{label} ({h}): a nested {nested} that is not on the allow-list (--allow-nested)")
            continue
        if nested and depth >= MAX_DEPTH:
            errors.append(f"{label} ({h}): nested archives more than {MAX_DEPTH} levels deep")
            continue
        if not is_pe and not nested:
            if is_art and kinds[aname] == "installer":
                errors.append(f"{label} ({h}): an installer that is not a PE")
                continue
            leaf = rel.replace("\\", "/").rsplit(": ", 1)[-1].rsplit("/", 1)[-1].lower()
            if is_art or leaf in known:
                continue
            if leaf in extra:
                if h != extra[leaf]:
                    errors.append(f"{label} ({h}): {leaf} is allowed only with SHA-256 {extra[leaf]} (--allow-file)")
                continue
            errors.append(f"{label} ({h}): not a PE and not a known data file (closed classification; --allow-file)")
            continue
        n += 1
        problems = []
        sset = signed[archs[aname]] if isinstance(signed, dict) else signed
        if h not in sset:
            problems.append(f"not on the signed list of {archs[aname]}" if isinstance(signed, dict) else "not on the signed list")
        if h not in cache:
            copy = Path(work) / f"pe{n:05d}" / Path(rel.replace("\\", "/")).name
            copy.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, copy)
            rc, text = verify(copy)
            vproblems, got = parse_verify(text, rc)
            cache[h] = (vproblems, got, certinfo(copy) if rc == 0 else None)
        vproblems, got, info = cache[h]
        problems += vproblems
        if info is None:
            problems.append("no signing certificate")
        else:
            more, hit_root = identity_problems(info, identity, mode == "release")
            problems += more
            rooted += hit_root
            if require_selfissued and norm_dn(info.get("Subject")) != norm_dn(info.get("Issuer")):
                problems.append("the CI self-test's leaf is not self-issued (Subject differs from Issuer)")
            found = set(c.lower() for c in (info.get("Chain") or []) + (info.get("Embedded") or []))
            hit = sorted(found & refuse_roots)
            if hit:
                problems.append(f"its chain or embedded certificates contain the refused (test) root {hit[0]}")
            if require_selfsigned and not info.get("RootSelfSigned"):
                problems.append("its built chain does not end in a self-signed root (a partial chain)")
            for r in sorted(require_roots - found):
                problems.append(f"the pinned test root {r} is in neither its chain nor its embedded certificates "
                                f"(the positive control failed)")
        if problems:
            errors += [f"{label} ({h}): {p}" for p in problems]
        else:
            lines.append(f"{label}: signed by {info.get('Subject')}, timestamped, on the signed list, sha256 {h}")
        if nested:
            seen_allowed.add(h)
            try:
                k = f"nested{n:05d}"
                inner = art.unpack(f, "x64", "nested", Path(work) / k, sevenzip,
                                   through_7z=not zipfile.is_zipfile(f))
            except (Fail, OSError, zipfile.BadZipFile) as e:
                errors.append(f"{label} ({h}): cannot be unpacked: {e}")
                continue
            work_list += [(aname, f"{rel}: {r}", p, depth + 1, False) for r, p in inner.files]
    if n == 0:
        errors.append("no PE found in any artefact")
    for h in sorted(set(allow) - seen_allowed):
        lines.append(f"note: the allowed nested archive {h} was not found")
    lines.append(f"{n} PEs and packages checked")
    if pin_root:
        lines.append(f"pinned root on {rooted} of {n} PEs ({'end of the built chain' if mode == 'release' else 'chain or embedded certificates'}): {pin_root}")
        if rooted == 0:
            errors.append(f"the pinned root {pin_root} was found on 0 of {n} PEs")
    return lines, errors


def read_signed(path):
    return {h for h, _ in art.read_sums(path)}


def read_signed_args(items):
    """`--signed` values: all `<arch>=<file>` gives {arch: set}; all bare files gives one set (their union)."""
    labelled = [i.partition("=") for i in items]
    if all(sep and k in ("x64", "arm64") for k, sep, _ in labelled):
        out = {k: read_signed(v) for k, _, v in labelled}
        if len(out) != len(items):
            raise Fail("--signed names an architecture twice")
        return out
    if any(sep and k in ("x64", "arm64") for k, sep, _ in labelled):
        raise Fail("--signed: either every value is <arch>=<file> or none is")
    out = set()
    for i in items:
        out |= read_signed(i)
    return out


def committed_test_root():
    env = HERE / "release-identity.env"
    for line in env.read_text(encoding="utf-8").splitlines():
        k, _, v = line.partition("=")
        if k == "REHEARSAL_TEST_ROOT_SHA256" and re.fullmatch(r"[0-9a-fA-F]{64}", v.strip()):
            return v.strip().lower()
    raise Fail(f"no REHEARSAL_TEST_ROOT_SHA256 in {env}: the test root can be neither refused nor required")


def refused_roots(mode):
    """The SHA-256 of the roots a chain may not contain in this mode: none in a rehearsal or the CI self-test, the
    committed test root in any other mode (it fails if that value is missing, so a release can never silently trust
    the test root)."""
    return frozenset() if mode in ("rehearsal", "selftest") else frozenset({committed_test_root()})


def required_roots(mode):
    """Rehearsal's positive control: the committed test root must be found on every PE."""
    return frozenset({committed_test_root()}) if mode == "rehearsal" else frozenset()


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


# ----------------------------------------------------------------------------------------------------------------
# The signer's questions about an uninstaller, and the ledger's reconciliation.


def uninstaller_problems(data, stub=None):
    """The reasons `data` is not an NSIS uninstaller the signer may sign (empty: it is one)."""
    problems = []
    if not (len(data) >= 0x40 and data[:2] == b"MZ"):
        return ["not a PE"]
    pe = art.u32(data, 0x3C)
    if data[pe : pe + 4] != b"PE\0\0":
        return ["not a PE"]
    machine = art.u16(data, pe + 4)
    if machine != X86:
        problems.append(f"machine {machine:#06x}, an NSIS uninstaller is x86 (0x014c)")
    s = art.nsis_first_header(data)
    if s is None:
        return problems + ["no NSIS first header on a 512-byte boundary"]
    if s < 0x200:
        problems.append(f"its first header is at {s:#x}, below 0x200")
    if not art.u32(data, s) & art.FH_FLAGS_UNINSTALL:
        problems.append("its first header's flags lack FH_FLAGS_UNINSTALL")
    try:
        art.pe_layout(data[:s])
    except Fail as e:
        problems.append(f"its stub [0, {s:#x}) is not a PE: {e}")
    if stub is not None and not problems:
        try:
            problems += art.uninstaller_check(data, art.Stub(stub))[1]
        except Fail as e:
            problems.append(f"the NSIS stub cannot be read: {e}")
    return problems


def read_ledger(path):
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        f = line.split("\t")
        if len(f) != 4 or f[0] not in ("listed", "installer", "uninstaller", "intent-listed", "intent-installer",
                                       "intent-uninstaller") or not all(
                re.fullmatch(r"[0-9a-f]{64}", x) for x in f[1:3]):
            raise Fail(f"{path}: not a ledger line (kind, pre, post, path): {line!r}")
        out.append(tuple(f))
    return out


def reconcile(ledgers, inputs, signed, assets, uninstallers):
    """errors of the ledger against the signed list. `ledgers` {label: [(kind, pre, post, path)]}, `inputs` the set of
    SHA-256 of the listed inputs, `signed` the set of signed.sha256's hashes, `assets` {arch: installer SHA-256},
    `uninstallers` {arch: SHA-256 of the uninstaller inside that installer}."""
    errors, posts = [], set()
    for arch in ("x64", "arm64"):
        if arch not in ledgers:
            errors.append(f"no ledger for {arch}: every architecture's bundle window has one (--ledger {arch}=file)")
        elif arch not in uninstallers:
            errors.append(f"no --uninstaller {arch}=<sha256> (the uninstaller inside that installer) is given")
    for label, entries in sorted(ledgers.items()):
        intents = collections.Counter((e[0][len("intent-"):], e[1], e[3]) for e in entries if e[0].startswith("intent-"))
        results = collections.Counter((e[0], e[1], e[3]) for e in entries if not e[0].startswith("intent-"))
        # By count, not membership: a failed attempt (an intent, no result) and a re-run (intent and result) leave
        # two intents against one result.
        for it, n in sorted((intents - results).items()):
            errors.append(f"ledger {label}: {it[2]} ({it[0]}) has {n} intent line(s) with no signature: a failed or "
                          f"interrupted signature")
        for r, n in sorted((results - intents).items()):
            errors.append(f"ledger {label}: {r[2]} ({r[0]}) was signed {n} time(s) with no intent line before it")
        entries = [e for e in entries if not e[0].startswith("intent-")]
        arch = label in ("x64", "arm64")
        count = {k: sum(1 for e in entries if e[0] == k) for k in ("installer", "uninstaller")}
        for k in ("installer", "uninstaller"):
            want = 1 if arch else 0
            if count[k] != want:
                errors.append(f"ledger {label}: {count[k]} {k} signatures, expected {want}")
        for kind, pre, post, path in entries:
            posts.add(post)
            if kind == "listed" and pre not in inputs:
                errors.append(f"ledger {label}: {path} was signed from {pre}, which is on no list of inputs")
            if post not in signed:
                errors.append(f"ledger {label}: {path}'s signed hash {post} is not on signed.sha256")
            if kind == "installer" and assets.get(label) != post:
                errors.append(f"ledger {label}: the installer's signed hash {post} is not the release asset's "
                              f"({assets.get(label)})")
            if kind == "uninstaller" and label in uninstallers and uninstallers[label] != post:
                errors.append(f"ledger {label}: the uninstaller's signed hash {post} is not the one inside the "
                              f"installer ({uninstallers[label]})")
    for h in sorted(signed - posts):
        errors.append(f"signed.sha256 lists {h}, which no ledger line made (a surplus signature)")
    return errors


def fake_nsis(uninstaller):
    """A minimal x86 PE with an NSIS first header at 0x200 (for tests; not a runnable program)."""
    stub = bytearray(art.pesec.fake_pe([".text"], opt_size=224, arch=X86))
    stub += bytes(0x200 - len(stub))
    flags = art.FH_FLAGS_UNINSTALL if uninstaller else 0
    return bytes(stub) + flags.to_bytes(4, "little") + art.NSIS_MAGIC + bytes(64)


def leaf_report(info, identity, mode):
    """(lines, errors) of `leaf`: what the signing certificate says, then the comparison with the pins."""
    lines = [f"Subject: {info.get('Subject')}", f"Issuer: {info.get('Issuer')}", "EKUs: " + ", ".join(info.get("Eku") or []),
             "Chain (SHA-256, leaf first): " + " ".join(info.get("Chain") or []),
             "Embedded (SHA-256): " + " ".join(info.get("Embedded") or [])]
    pin_root = (identity.get("root_sha256") or "").strip().lower()
    if not ROOT_RE.fullmatch(pin_root):
        return lines, ["the identity pins no valid root_sha256"]
    if not norm_dn(identity.get("subject", "")) or not pinned_ekus(identity) or not (identity.get("issuer") or identity.get("issuer_pattern")):
        return lines, ["the identity leaves the subject, the issuer or the EKUs unpinned"]
    errors, rooted = identity_problems(info, identity, mode == "release")
    refused = {c.lower() for c in (info.get("Chain") or []) + (info.get("Embedded") or [])} & refused_roots(mode)
    if refused:
        errors.append(f"its chain or embedded certificates contain the refused (test) root {sorted(refused)[0]}")
    if not errors:
        lines.append(f"pinned root on 1 of 1 leaf: {pin_root}")
    return lines, errors


def leaf_main(argv):
    ap = argparse.ArgumentParser(prog="leaf")
    ap.add_argument("file")
    ap.add_argument("--identity", required=True)
    ap.add_argument("--mode", required=True, choices=("rehearsal", "release"))
    a = ap.parse_args(argv)
    try:
        ident = json.loads(Path(a.identity).read_text(encoding="utf-8"))
        info = cert_info(a.file)
    except (Fail, OSError, json.JSONDecodeError) as e:
        print(f"e7-verify-signatures: {e}", file=sys.stderr)
        return 1
    return report(*leaf_report(info, ident, a.mode))


def pairs(items, what):
    out = {}
    for it in items or []:
        k, sep, v = it.partition("=")
        if not sep:
            raise Fail(f"{what}: expected <label>=<value>, got {it!r}")
        out[k] = v
    return out


def main(argv):
    if argv and argv[0] == "uninstaller-check":
        ap = argparse.ArgumentParser(prog="uninstaller-check")
        ap.add_argument("file")
        ap.add_argument("--stub")
        a = ap.parse_args(argv[1:])
        try:
            stub = Path(a.stub).read_bytes() if a.stub else None
            problems = uninstaller_problems(Path(a.file).read_bytes(), stub)
        except OSError as e:
            problems = [str(e)]
        if problems:
            print("; ".join(problems))
            return 1
        print("an NSIS uninstaller")
        return 0
    if argv and argv[0] == "leaf":
        return leaf_main(argv[1:])
    if argv and argv[0] == "fake-nsis":
        out = Path(argv[1])
        out.write_bytes(fake_nsis("--installer" not in argv[2:]))
        return 0
    if argv and argv[0] == "reconcile":
        ap = argparse.ArgumentParser(prog="reconcile")
        ap.add_argument("--signed", required=True)
        ap.add_argument("--ledger", action="append", required=True)
        ap.add_argument("--inputs", action="append", required=True)
        ap.add_argument("--asset", action="append", default=[])
        ap.add_argument("--uninstaller", action="append", default=[])
        a = ap.parse_args(argv[1:])
        try:
            ledgers = {k: read_ledger(v) for k, v in pairs(a.ledger, "--ledger").items()}
            inputs = {h for f in a.inputs for h, _ in art.read_sums(f)}
            assets = {k: sha256_file(v) for k, v in pairs(a.asset, "--asset").items()}
            errors = reconcile(ledgers, inputs, read_signed(a.signed), assets, pairs(a.uninstaller, "--uninstaller"))
        except (Fail, OSError) as e:
            print(f"e7-verify-signatures: {e}", file=sys.stderr)
            return 1
        return report([f"ledgers: {', '.join(sorted(ledgers))}"], errors)
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("dir", nargs="?")
    ap.add_argument("--signed", action="append", default=[],
                    help="a signed.sha256: <arch>=<file> (one per architecture; an artefact's PEs must be on its own "
                         "architecture's list) or a bare <file> (one list for every artefact)")
    ap.add_argument("--identity")
    ap.add_argument("--subject")
    ap.add_argument("--issuer")
    ap.add_argument("--eku", action="append", default=[],
                    help="a pinned EKU OID; repeat for the closed set (the leaf's EKUs must equal it exactly)")
    ap.add_argument("--mode", choices=("rehearsal", "release", "selftest"),
                    help="rehearsal: the Public Trust Test chain may be trusted; any other mode refuses a chain that "
                         "contains the committed test root (REHEARSAL_TEST_ROOT_SHA256 of scripts/release-identity.env) and "
                         "requires a self-signed root; rehearsal also requires that test root on every PE; selftest "
                         "(the CI self-test's throwaway certificate) does neither")
    ap.add_argument("--allow-nested", action="append", default=[])
    ap.add_argument("--allow-file", action="append", default=[],
                    help="<base name>=<sha256>: a non-PE file that may exist, only with that content")
    ap.add_argument("--allow-unpinned", action="store_true",
                    help="the rehearsal's first run only: the issuer and EKU may be unpinned (never the subject)")
    ap.add_argument("--version")
    ap.add_argument("--signtool")
    ap.add_argument("--sevenzip")
    a = ap.parse_args(argv)
    if a.self_test:
        return self_test()
    if not (a.dir and a.signed):
        ap.error("a folder and --signed (or --self-test)")
    if not a.mode:
        ap.error("--mode rehearsal|release is required")
    if a.mode == "selftest" and a.identity:
        ap.error("--mode selftest refuses --identity (the CI self-test's pins are flags; a release or rehearsal pins an identity)")
    try:
        ident = json.loads(Path(a.identity).read_text(encoding="utf-8")) if a.identity else {}
        for k in ("subject", "issuer"):
            if getattr(a, k):
                ident[k] = getattr(a, k)
        if a.eku:
            ident["ekus"] = list(a.eku)
        signed = read_signed_args(a.signed)
        extra = {}
        for item in a.allow_file:
            name, sep, digest = item.partition("=")
            if not sep or not re.fullmatch(r"[0-9a-fA-F]{64}", digest):
                raise Fail(f"--allow-file {item!r}: expected <base name>=<64 hex SHA-256>; a name alone no longer passes")
            extra[name] = digest
        refuse = refused_roots(a.mode)
        require = required_roots(a.mode)
        exe = find_signtool(a.signtool)
        with tempfile.TemporaryDirectory() as work:
            work = Path(work)
            found = art.find_artefacts(a.dir, a.version) if a.version else discover(a.dir)
            if not found:
                raise Fail(f"no installer or zip in {a.dir}")
            arts = [art.unpack(p, arch, kind, work / "unpacked" / f"{arch}-{kind}-{i}", a.sevenzip)
                    for i, (p, arch, kind) in enumerate(found)]
            return report(*check(arts, signed, ident, lambda p: run_signtool(exe, p), cert_info, work / "verify",
                                 frozenset(a.allow_nested), a.sevenzip, a.allow_unpinned, extra, refuse, require,
                                 a.mode == "release", a.mode, a.mode == "selftest"))
    except (Fail, OSError, zipfile.BadZipFile, json.JSONDecodeError) as e:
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
    p, s = parse_verify(GOOD.replace("Hash of file (sha256):", "Hash of file (sha1):"), 0)
    ok("parse: a digest line other than sha256 fails", any("SHA256" in x for x in p))
    two = GOOD.replace("Successfully verified", "Signature Index: 1\nHash of file (sha256): " + "A" * 64 + "\n\nSuccessfully verified")
    p, s = parse_verify(two, 0)
    ok("parse: a second signature block fails", any("2 signature blocks" in x for x in p))
    ok("dn: commas inside quotes and the order of RDNs", norm_dn('CN=A ,O="Big, Inc" ,C=US') == 'CN=A, O="Big, Inc", C=US'
       and norm_dn("CN=A, O=B") != norm_dn("O=B, CN=A") and split_dn(r"CN=A\, B, O=C") == [r"CN=A\, B", "O=C"])

    ident = {"subject": "CN=LitePack Test", "issuer": "CN=LitePack Test", "ekus": ["1.3.6.1.5.5.7.3.3"]}
    good_info = {"Subject": "CN=LitePack Test", "Issuer": "CN=LitePack Test", "Eku": ["1.3.6.1.5.5.7.3.3"]}
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        pe = art.pesec.fake_pe([".text", ".rdata"])
        files = {n: pe + n.encode() for n in ("a.exe", "b.exe", "c.dll")}
        hashes = {n: hashlib.sha256(b).hexdigest() for n, b in files.items()}
        count = [0]

        def make(label, members):
            z = d / f"{label}-0.1.0-windows-x64-cli.zip"
            with zipfile.ZipFile(z, "w") as zf:
                for n, b in members.items():
                    zf.writestr(n, b)
            return [art.unpack(z, "x64", "cli", d / "u" / label)]

        by_hash = {hashes["a.exe"]: (0, GOOD), hashes["b.exe"]: (0, GOOD)}
        infos = {hashes["a.exe"]: good_info, hashes["b.exe"]: good_info}

        def verify(path):
            return by_hash.get(sha256_file(path), (1, "SignTool Error: No signature found.\n"))

        def certinfo(path):
            return infos.get(sha256_file(path), {"Subject": None, "Issuer": None, "Eku": []})

        def run(label, members, signed, identity=ident, allow=frozenset(), **kw):
            count[0] += 1
            return check(make(label, members), signed, identity, verify, certinfo, d / f"w{count[0]}", allow, **kw)

        full = {"LitePack/a.exe": files["a.exe"], "LitePack/b.exe": files["b.exe"], "LitePack/THIRD-PARTY-NOTICES": b"hi",
                "LitePack/README.txt": b"hi"}
        signed = {hashes["a.exe"], hashes["b.exe"]}
        lines, errors = run("good", full, signed)
        ok("check: signed PEs pass, a known data file is not a PE", errors == [] and lines[-1] == "2 PEs and packages checked")
        lines, errors = run("unsigned", {**full, "LitePack/c.dll": files["c.dll"]}, signed)
        ok("check: an unsigned PE fails (not on the list, signtool refuses)",
           any("c.dll" in e and "not on the signed list" in e for e in errors) and any("No signature" in e for e in errors))
        lines, errors = run("notlisted", full, {hashes["a.exe"]})
        ok("check: a signed PE missing from the list fails", len(errors) == 1 and "b.exe" in errors[0])
        by_hash[hashes["b.exe"]] = (2, NO_TIMESTAMP)
        lines, errors = run("nots", full, signed)
        ok("check: a PE without a timestamp fails", any("b.exe" in e and "not timestamped" in e for e in errors))
        by_hash[hashes["b.exe"]] = (0, GOOD)
        lines, errors = run("subject", full, signed, {**ident, "subject": "CN=Someone Else"})
        ok("check: the wrong subject fails", sum("expected 'CN=Someone Else'" in e for e in errors) == 2)
        lines, errors = run("subject-dn", full, signed, {**ident, "subject": "CN=LitePack Test, O=Nobody"})
        ok("check: a longer expected DN does not match the bare CN", sum("signed by" in e for e in errors) == 2)
        infos[hashes["b.exe"]] = {**good_info, "Subject": "CN=Big\\, Co, O=X"}
        lines, errors = run("comma", full, signed, {**ident, "subject": "CN=Big\\, Co, O=X"})
        ok("check: a comma inside a name is not truncated", sum("signed by" in e for e in errors) == 1)
        infos[hashes["b.exe"]] = good_info
        lines, errors = run("issuer", full, signed, {**ident, "issuer": "CN=Other CA"})
        ok("check: the wrong issuer fails", sum("issued by" in e for e in errors) == 2)
        lines, errors = run("eku", full, signed, {**ident, "ekus": ["1.2.3"]})
        ok("check: a wrong EKU fails (one missing, one extra)",
           sum("missing ['1.2.3']" in e and "extra ['1.3.6.1.5.5.7.3.3']" in e for e in errors) == 2)
        lines, errors = run("eku-missing", full, signed, {**ident, "ekus": ["1.3.6.1.5.5.7.3.3", "1.3.6.1.4.1.311.97.1.0"]})
        ok("check: a pinned EKU the leaf lacks fails", sum("missing ['1.3.6.1.4.1.311.97.1.0']" in e for e in errors) == 2)
        infos[hashes["b.exe"]] = {**good_info, "Eku": ["1.3.6.1.5.5.7.3.3", "1.3.6.1.4.1.311.10.3.13"]}
        lines, errors = run("eku-extra", full, signed)
        ok("check: an EKU the pin does not list fails (a closed set)",
           len(errors) == 1 and "b.exe" in errors[0] and "extra ['1.3.6.1.4.1.311.10.3.13']" in errors[0])
        infos[hashes["b.exe"]] = good_info
        lines, errors = run("eku-legacy", full, signed, {"subject": "CN=LitePack Test", "issuer": "CN=LitePack Test", "eku": "1.3.6.1.5.5.7.3.3"})
        ok("check: the older single `eku` key still pins a one-element set", errors == [])
        lines, errors = run("unpinned-ekus", full, signed, {**ident, "ekus": []})
        ok("check: empty EKU pins fail closed with a message that names what to pin",
           len(errors) == 1 and "eku is not pinned" in errors[0] and "1.3.6.1.4.1.311.97.1.0" in errors[0])
        unpinned = {"subject": "CN=LitePack Test", "issuer": "", "eku": ""}
        lines, errors = run("unpinned", full, signed, unpinned)
        ok("check: an unpinned issuer fails by default", len(errors) == 1 and "issuer is not pinned" in errors[0])
        lines, errors = run("unpinned-eku", full, signed, {**unpinned, "issuer": "CN=LitePack Test"})
        ok("check: an unpinned EKU fails by default", len(errors) == 1 and "eku is not pinned" in errors[0])
        # One signed list per architecture: a PE on the other architecture's list fails.
        lines, errors = run("per-arch-ok", full, {"x64": signed, "arm64": set()})
        ok("check: signed lists per architecture pass when the PEs are on their own", errors == [])
        lines, errors = run("per-arch-bad", full, {"x64": {hashes["a.exe"]}, "arm64": signed})
        ok("check: a PE only on the other architecture's list fails",
           len(errors) == 1 and "b.exe" in errors[0] and "not on the signed list of x64" in errors[0])
        # The test root: refused by its SHA-256 whatever the store holds.
        root = "ab" * 32
        infos[hashes["b.exe"]] = {**good_info, "Chain": ["cd" * 32, root.upper()]}
        lines, errors = run("test-root", full, signed, refuse_roots=frozenset({root}))
        ok("check: a chain containing the refused test root fails (case aside)",
           len(errors) == 1 and "b.exe" in errors[0] and "refused (test) root" in errors[0])
        lines, errors = run("test-root-allowed", full, signed)
        ok("check: the same chain passes when nothing is refused (rehearsal)", errors == [])
        infos[hashes["b.exe"]] = good_info
        infos[hashes["b.exe"]] = {**good_info, "Chain": ["cd" * 32], "Embedded": [root.upper()]}
        lines, errors = run("test-root-embedded", full, signed, refuse_roots=frozenset({root}))
        ok("check: the test root only among the embedded certificates is refused (a partial built chain cannot hide it)",
           len(errors) == 1 and "b.exe" in errors[0] and "embedded certificates contain the refused" in errors[0])
        infos[hashes["b.exe"]] = {**good_info, "RootSelfSigned": False}
        lines, errors = run("partial", full, signed, require_selfsigned=True)
        ok("check: outside a rehearsal a chain that does not end in a self-signed root fails",
           len(errors) == 2 and all("partial chain" in e for e in errors))
        infos[hashes["a.exe"]] = {**good_info, "RootSelfSigned": True, "Chain": [root]}
        infos[hashes["b.exe"]] = {**good_info, "RootSelfSigned": True, "Embedded": [root.upper()]}
        lines, errors = run("control-ok", full, signed, require_roots=frozenset({root}), require_selfsigned=True)
        ok("check: the positive control passes when every PE shows the pinned root (chain or embedded)", errors == [])
        infos[hashes["b.exe"]] = {**good_info, "RootSelfSigned": True}
        lines, errors = run("control-missing", full, signed, require_roots=frozenset({root}))
        ok("check: the positive control fails on a PE that shows no pinned root",
           len(errors) == 1 and "b.exe" in errors[0] and "positive control failed" in errors[0])
        infos[hashes["a.exe"]] = good_info
        infos[hashes["b.exe"]] = good_info
        ok("required_roots: rehearsal requires the committed root, release and selftest none",
           len(required_roots("rehearsal")) == 1 and required_roots("release") == frozenset() == required_roots("selftest"))
        ok("refused_roots: the CI self-test refuses none", refused_roots("selftest") == frozenset())
        ok("refused_roots: a rehearsal refuses none", refused_roots("rehearsal") == frozenset())
        ok("refused_roots: any other mode refuses the committed test root", len(refused_roots("release")) == 1)
        # E7-3 part 2b-2: the production identity's shape (a pinned root, an issuer pattern, the closed EKU set), proved
        # with a synthetic chain: leaf, an intermediate, the root.
        prod_root = "5367f20c7ade0e2bca790915056d086b720c33c1fa2a2661acf787e3292e1270"
        prod_ekus = ["1.3.6.1.4.1.311.97.1.0", "1.3.6.1.5.5.7.3.3", "1.3.6.1.4.1.311.97.1.2.3.4.5"]
        prod = {"subject": "CN=Some Body, O=Some Body, C=CA", "ekus": prod_ekus, "root_sha256": prod_root,
                "issuer_pattern": r"CN=Microsoft ID Verified CS (EOC|AOC) CA \d\d, O=Microsoft Corporation, C=US"}
        prod_info = {"Subject": prod["subject"], "Issuer": "CN=Microsoft ID Verified CS EOC CA 04, O=Microsoft Corporation, C=US",
                     "Eku": list(reversed(prod_ekus)), "Chain": ["aa" * 32, "bb" * 32, prod_root.upper()], "RootSelfSigned": True}
        infos[hashes["a.exe"]] = infos[hashes["b.exe"]] = prod_info
        lines, errors = run("prod-ok", full, signed, prod, mode="release", require_selfsigned=True, refuse_roots=frozenset({"ab" * 32}))
        ok("check: the production identity passes (pattern, closed EKUs, chain ending in the pinned root), counted per PE",
           errors == [] and any(l.startswith("pinned root on 2 of 2 PEs") for l in lines))
        infos[hashes["a.exe"]] = infos[hashes["b.exe"]] = {**prod_info, "Issuer": "CN=Microsoft ID Verified CS AOC CA 03, O=Microsoft Corporation, C=US"}
        lines, errors = run("prod-aoc", full, signed, prod, mode="release")
        ok("check: the other numbered intermediate (AOC 03) matches the pattern", errors == [])
        for what, bad in (("an unrelated CA", "CN=Evil CA, O=Microsoft Corporation, C=US"),
                          ("a suffix after the pattern", "CN=Microsoft ID Verified CS EOC CA 04, O=Microsoft Corporation, C=US, OU=x"),
                          ("a third letter group", "CN=Microsoft ID Verified CS XOC CA 04, O=Microsoft Corporation, C=US"),
                          ("a one-digit number", "CN=Microsoft ID Verified CS EOC CA 4, O=Microsoft Corporation, C=US")):
            infos[hashes["a.exe"]] = infos[hashes["b.exe"]] = {**prod_info, "Issuer": bad}
            lines, errors = run(f"prod-issuer-{what[:6]}", full, signed, prod, mode="release")
            ok(f"check: {what} fails the issuer pattern", sum("issuer pattern" in e for e in errors) == 2)
        infos[hashes["a.exe"]] = infos[hashes["b.exe"]] = {**prod_info, "Chain": ["aa" * 32, prod_root, "bb" * 32]}
        lines, errors = run("prod-root-mid", full, signed, prod, mode="release")
        ok("check: in release the pinned root must END the chain (mid-chain fails, on 0 of 2 PEs)",
           sum("not the end of its built chain" in e for e in errors) == 2 and any("0 of 2 PEs" in e for e in errors))
        infos[hashes["a.exe"]] = infos[hashes["b.exe"]] = {**prod_info, "Chain": ["aa" * 32, "bb" * 32, "cc" * 32]}
        lines, errors = run("prod-other-root", full, signed, prod, mode="release")
        ok("check: another root fails and N3 reports 0 PEs", any("found on 0 of 2 PEs" in e for e in errors))
        infos[hashes["a.exe"]] = infos[hashes["b.exe"]] = {**prod_info, "Eku": prod_ekus + ["1.3.6.1.4.1.311.10.3.13"]}
        lines, errors = run("prod-test-eku", full, signed, prod, mode="release")
        ok("check: the Test profile's EKU is extra in production", sum("extra ['1.3.6.1.4.1.311.10.3.13']" in e for e in errors) == 2)
        infos[hashes["a.exe"]] = infos[hashes["b.exe"]] = prod_info
        lines, errors = run("prod-no-root-pin", full, signed, {k: v for k, v in prod.items() if k != "root_sha256"}, mode="release")
        ok("check: a release or rehearsal identity without root_sha256 fails", len(errors) == 1 and "pins no root_sha256" in errors[0])
        lines, errors = run("prod-bad-root-pin", full, signed, {**prod, "root_sha256": "12"}, mode="release")
        ok("check: a root_sha256 that is not 64 hex fails", len(errors) == 1 and "64 hex" in errors[0])
        lines, errors = run("prod-bad-pattern", full, signed, {**prod, "issuer_pattern": "("}, mode="release")
        ok("check: an issuer_pattern that is not a regular expression fails", len(errors) == 1 and "regular expression" in errors[0])
        lines, errors = run("prod-rehearsal-embedded", full, signed, prod, mode="rehearsal")
        ok("check: in a rehearsal the pinned root may be anywhere in the chain or the embedded certificates", errors == [])
        infos[hashes["a.exe"]] = infos[hashes["b.exe"]] = {**good_info, "Chain": ["aa" * 32, "bb" * 32]}
        lines, errors = run("selfissued-ok", full, signed, mode="selftest", require_selfissued=True)
        ok("check: the self-test's leaf is self-issued", errors == [])
        infos[hashes["a.exe"]] = infos[hashes["b.exe"]] = {**good_info, "Issuer": "CN=Someone Else"}
        lines, errors = run("selfissued-bad", full, signed, {**ident, "issuer": ""}, mode="selftest", require_selfissued=True, allow_unpinned=True)
        ok("check: a leaf that is not self-issued fails in the self-test mode", sum("not self-issued" in e for e in errors) == 2)
        infos[hashes["a.exe"]] = good_info
        infos[hashes["b.exe"]] = good_info
        for argv in (["x", "--signed", "y", "--identity", "z.json", "--mode", "selftest"],):
            try:
                main(argv)
                refused = False
            except SystemExit:
                refused = True
            ok("main: --mode selftest refuses --identity", refused)
        lines, errors = leaf_report(prod_info, prod, "release")
        ok("leaf: the production leaf passes and prints subject, issuer, EKUs and chain",
           errors == [] and lines[0].startswith("Subject: ") and any(l.startswith("EKUs: ") for l in lines) and lines[-1].startswith("pinned root on 1 of 1"))
        lines, errors = leaf_report({**prod_info, "Subject": "CN=Other"}, prod, "release")
        ok("leaf: a wrong subject fails", len(errors) == 1 and "expected" in errors[0])
        lines, errors = leaf_report({**prod_info, "Chain": ["aa" * 32, committed_test_root()]}, prod, "release")
        ok("leaf: the committed test root is refused outside a rehearsal", any("refused (test) root" in e for e in errors))
        lines, errors = leaf_report(prod_info, {**prod, "ekus": []}, "release")
        ok("leaf: an identity with an empty pin fails", len(errors) == 1 and "unpinned" in errors[0])
        lines, errors = leaf_report({**good_info, "Chain": [committed_test_root()], "Embedded": []}, {**ident, "root_sha256": committed_test_root()}, "rehearsal")
        ok("leaf: the rehearsal's test root is the pinned one", errors == [])
        for name in ("signing-identity.json", "signing-identity-rehearsal.json"):
            idn = json.loads((HERE / name).read_text(encoding="utf-8"))
            ok(f"{name}: subject, a 64-hex root, a closed EKU set and an issuer or pattern are all pinned",
               bool(idn["subject"]) and bool(ROOT_RE.fullmatch(idn["root_sha256"])) and len(pinned_ekus(idn)) == 3
               and bool(idn.get("issuer") or idn.get("issuer_pattern")))
        prod_file = json.loads((HERE / "signing-identity.json").read_text(encoding="utf-8"))
        reh_file = json.loads((HERE / "signing-identity-rehearsal.json").read_text(encoding="utf-8"))
        ok("signing identities: production's root is not the test root, its EKUs lack the Test profile's, its pattern compiles",
           prod_file["root_sha256"] != committed_test_root() and reh_file["root_sha256"] == committed_test_root()
           and "1.3.6.1.4.1.311.10.3.13" not in prod_file["ekus"] and re.compile(prod_file["issuer_pattern"]).groups == 1)
        lines, errors = run("unpinned-ok", full, signed, unpinned, allow_unpinned=True)
        ok("check: --allow-unpinned passes with two notes", errors == [] and sum(l.startswith("note:") for l in lines) == 2)
        lines, errors = run("nosubject", full, signed, {"subject": "", "issuer": "", "eku": ""}, allow_unpinned=True)
        ok("check: an empty expected subject fails even with --allow-unpinned", len(errors) == 1 and "not set" in errors[0])
        lines, errors = run("unclassified", {**full, "LitePack/data.bin": b"x"}, signed)
        ok("check: a member that is not a PE and not a known data file fails", any("data.bin" in e and "closed classification" in e for e in errors))
        xh = hashlib.sha256(b"x").hexdigest()
        lines, errors = run("allowfile", {**full, "LitePack/data.bin": b"x"}, signed, extra_files={"DATA.BIN": xh})
        ok("check: --allow-file with its hash lets a named data file pass", errors == [])
        lines, errors = run("allowfile-other", {**full, "LitePack/data.bin": b"y"}, signed, extra_files={"DATA.BIN": xh})
        ok("check: a named data file with other content fails", any("allowed only with SHA-256" in e for e in errors))
        p, s = parse_verify("Number of errors: 0\n", 0)
        ok("parse: no signature block fails, and the digest line is always required",
           any("0 signature blocks" in x for x in p) and any("SHA256" in x for x in p))
        lines, errors = check([], signed, ident, verify, certinfo, d / "wx")
        ok("check: nothing to check fails", any("no PE" in e for e in errors))

        # Nested archives: any archive or installer inside an asset fails unless allow-listed, and an allowed one is
        # unpacked and checked in turn.
        def zipbytes(members):
            import io
            b = io.BytesIO()
            with zipfile.ZipFile(b, "w") as zf:
                for n, data in members.items():
                    zf.writestr(n, data)
            return b.getvalue()

        inner_bad = zipbytes({"c.dll": files["c.dll"], "a.exe": files["a.exe"]})
        inner_good = zipbytes({"a.exe": files["a.exe"]})
        nested = {**full, "LitePack/inner.zip": inner_bad}
        lines, errors = run("nested-bad", nested, signed)
        ok("check: a nested zip fails unless allowed", any("inner.zip" in e and "nested zip" in e for e in errors))
        hb = hashlib.sha256(inner_bad).hexdigest()
        by_hash[hb] = (0, GOOD)
        infos[hb] = good_info
        lines, errors = run("nested-allowed-bad", nested, signed | {hb}, allow=frozenset({hb}))
        ok("check: an allowed nested zip is unpacked and its unsigned PE fails",
           any("inner.zip: c.dll" in e and "not on the signed list" in e for e in errors))
        hg = hashlib.sha256(inner_good).hexdigest()
        by_hash[hg] = (0, GOOD)
        infos[hg] = good_info
        lines, errors = run("nested-allowed-good", {**full, "LitePack/inner.zip": inner_good}, signed | {hg},
                            allow=frozenset({hg}))
        ok("check: an allowed nested zip of signed PEs passes", errors == [] and lines[-1] == "4 PEs and packages checked")
        for label, magic in (("7z", b"7z\xbc\xaf\x27\x1c" + bytes(30)), ("cab", b"MSCF" + bytes(30)),
                             ("ole", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(30))):
            lines, errors = run("nested-" + label, {**full, "LitePack/x.bin": magic}, signed)
            ok(f"check: a nested {label} fails", any("x.bin" in e and "allow-list" in e for e in errors))
        # G1: a member named like its artefact is still a member.
        selfnamed = "selfnamed-0.1.0-windows-x64-cli.zip"
        lines, errors = run("selfnamed", {**full, selfnamed: inner_bad}, signed)
        ok("check: a member named like its artefact is checked as a nested zip",
           any(f"{selfnamed}" in e and "nested zip" in e for e in errors))
        import io, tarfile as tf
        tb = io.BytesIO()
        with tf.open(fileobj=tb, mode="w") as t:
            ti = tf.TarInfo("c.dll")
            ti.size = 3
            t.addfile(ti, io.BytesIO(b"abc"))
        iso = bytearray(0x8100)
        iso[0x8001:0x8006] = b"CD001"
        for label, blob in (("junkzip", b"JUNK" * 40 + inner_bad), ("tar", tb.getvalue()), ("bzip2", b"BZh9" + bytes(40)),
                            ("zstd", b"\x28\xb5\x2f\xfd" + bytes(40)), ("wim", b"MSWIM\x00\x00\x00" + bytes(40)),
                            ("xz", b"\xfd7zXZ\x00" + bytes(40)), ("iso", bytes(iso)), ("rar", b"Rar!\x1a\x07" + bytes(40))):
            lines, errors = run("nested-" + label, {**full, "LitePack/x.bin": blob}, signed)
            ok(f"check: a nested {label} fails", any("x.bin" in e and "allow-list" in e for e in errors))
        lines, errors = run("nested-nsis", {**full, "LitePack/setup.exe": fake_nsis(False)}, signed)
        ok("check: a nested NSIS installer fails", any("nested NSIS installer" in e for e in errors))
        lines, errors = run("nested-uninst", {**full, "LitePack/uninstall.exe": fake_nsis(True)}, signed)
        ok("check: an NSIS uninstaller is a PE, not a nested installer", not any("a nested" in e for e in errors))

        # The data files make-zips.py puts in its zips, taken from its own definitions so the two cannot drift.
        mz = _load("make_zips", "make-zips.py")
        for sub_name in ("bin", "repo"):
            (d / sub_name).mkdir()
        for n in (mz.GUI,) + mz.CLI_EXES:
            (d / "bin" / n).write_bytes(b"x")
        for n in mz.REPO_FILES:
            (d / "repo" / n).write_bytes(b"x")
        portable, cli = mz.contents(d / "bin", d / "repo")
        data_names = sorted({n for n in {**portable, **cli} if not n.endswith(".exe")})
        ok("make-zips: the README is among the data files checked", mz.README in data_names)
        lines, errors = run("makezips", {"LitePack/a.exe": files["a.exe"], **{f"LitePack/{n}": b"data" for n in data_names}}, signed)
        ok("check: every non-PE member make-zips.py writes is a known file (" + ", ".join(data_names) + ")",
           errors == [] and data_names != [])
        # A tar that cannot be read is an error, not "not a tar".
        import unittest.mock as um
        with um.patch.object(tarfile, "is_tarfile", side_effect=OSError("disk error")):
            lines, errors = run("tarerr", {**full, "LitePack/x.bin": b"data"}, signed)
        ok("check: a read error on a member is reported", any("x.bin" in e and "read error" in e for e in errors))
        # An artefact of kind installer that is not a PE fails.
        zi = d / "notpe-setup.zip"
        with zipfile.ZipFile(zi, "w") as zf:
            zf.writestr("LitePack/a.exe", files["a.exe"])
        inst = art.unpack(zi, "x64", "installer", d / "u" / "notpe", through_7z=False)
        lines, errors = check([inst], signed, ident, verify, certinfo, d / "wnotpe")
        ok("check: an installer artefact that is not a PE fails", any("an installer that is not a PE" in e for e in errors))

        # The uninstaller question and the ledger.
        ok("uninstaller: a fake x86 NSIS uninstaller passes", uninstaller_problems(fake_nsis(True)) == [])
        ok("uninstaller: an installer (no flag) fails", any("FH_FLAGS_UNINSTALL" in x for x in uninstaller_problems(fake_nsis(False))))
        ok("uninstaller: an x64 PE fails", any("x86" in x for x in uninstaller_problems(files["a.exe"])))
        ok("uninstaller: a text file fails", uninstaller_problems(b"hello") == ["not a PE"])
        up = d / "u.exe"
        up.write_bytes(fake_nsis(True))
        ok("uninstaller-check: the command's exit codes", main(["uninstaller-check", str(up)]) == 0
           and main(["uninstaller-check", str(d / "nothing")]) == 1)
        sub = d / "gen.exe"
        main(["fake-nsis", str(sub), "--installer"])
        ok("fake-nsis: --installer writes the no-flag variant", uninstaller_problems(sub.read_bytes()) != [])

        H = lambda c: c * 64
        def with_intents(entries):
            return [("intent-" + k, pre, "0" * 64, path) for k, pre, post, path in entries] + entries

        led = {
            "listed": with_intents([("listed", H("1"), H("a"), "p/a.exe")]),
            "x64": with_intents([("installer", H("2"), H("b"), "i.exe"), ("uninstaller", H("3"), H("c"), "u.exe"),
                                 ("listed", H("4"), H("d"), "n.dll")]),
            "arm64": with_intents([("installer", H("5"), H("e"), "j.exe"), ("uninstaller", H("6"), H("f"), "v.exe")]),
        }
        inputs = {H("1"), H("4")}
        sg = {H(c) for c in "abcdef"}
        assets = {"x64": H("b"), "arm64": H("e")}
        un = {"x64": H("c"), "arm64": H("f")}
        ok("reconcile: a complete ledger passes", reconcile(led, inputs, sg, assets, un) == [])
        ok("reconcile: a surplus signed hash fails", any("surplus" in e for e in reconcile(led, inputs, sg | {H("9")}, assets, un)))
        ok("reconcile: a ledger post missing from signed.sha256 fails",
           any("not on signed.sha256" in e for e in reconcile(led, inputs, sg - {H("a")}, assets, un)))
        ok("reconcile: a listed pre-hash that is no input fails", any("no list of inputs" in e for e in reconcile(led, {H("1")}, sg, assets, un)))
        ok("reconcile: an installer that is not the asset fails",
           any("release asset" in e for e in reconcile(led, inputs, sg, {**assets, "x64": H("0")}, un)))
        ok("reconcile: an uninstaller that is not the installer's fails",
           any("inside the installer" in e for e in reconcile(led, inputs, sg, assets, {**un, "arm64": H("0")})))
        ok("reconcile: both architecture labels are required",
           any("no ledger for arm64" in e for e in reconcile({k: v for k, v in led.items() if k != "arm64"}, inputs,
                                                            sg - {H("e"), H("f")}, assets, un)))
        ok("reconcile: a listed-only call fails", any("no ledger for x64" in e for e in reconcile(
            {"listed": led["listed"]}, inputs, {H("a")}, {}, {})))
        ok("reconcile: --uninstaller is mandatory for each architecture",
           any("no --uninstaller arm64" in e for e in reconcile(led, inputs, sg, assets, {"x64": H("c")})))
        no_result = {**led, "listed": led["listed"][:1]}
        ok("reconcile: an intent without its signature fails", any("no signature" in e
           for e in reconcile(no_result, inputs, sg - {H("a")}, assets, un)))
        no_intent = {**led, "listed": led["listed"][1:]}
        ok("reconcile: a signature without its intent fails", any("no intent line" in e
           for e in reconcile(no_intent, inputs, sg, assets, un)))
        twice = {**led, "listed": [led["listed"][0]] + led["listed"]}
        ok("reconcile: a failed attempt plus a re-run (two intents, one result) fails",
           any("2 intent line" in e or "1 intent line" in e for e in reconcile(twice, inputs, sg, assets, un)))
        two_inst = {**led, "x64": led["x64"] + with_intents([("installer", H("7"), H("9"), "k.exe")])}
        ok("reconcile: a second installer in a window fails",
           any("2 installer" in e for e in reconcile(two_inst, inputs, sg | {H("9")}, assets, un)))
        no_un = {**led, "arm64": [e for e in led["arm64"] if "uninstaller" not in e[0]]}
        ok("reconcile: a window without an uninstaller fails",
           any("0 uninstaller" in e for e in reconcile(no_un, inputs, sg - {H("f")}, assets, un)))
        stray = {**led, "listed": led["listed"] + with_intents([("installer", H("8"), H("a"), "x.exe")])}
        ok("reconcile: an installer outside a window fails", any("listed: 1 installer" in e for e in reconcile(stray, inputs, sg, assets, un)))
        lf = d / "ledger"
        lf.write_text(f"listed\t{H('1')}\t{H('a')}\tC:\\p\\a.exe\n", encoding="utf-8")
        ok("read_ledger: a line with its path", read_ledger(lf) == [("listed", H("1"), H("a"), "C:\\p\\a.exe")])
        lf.write_text("listed\tx\ty\tz\n", encoding="utf-8")
        try:
            read_ledger(lf)
            ok("read_ledger: a bad line fails", False)
        except Fail:
            ok("read_ledger: a bad line fails", True)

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
