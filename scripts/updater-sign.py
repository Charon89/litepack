"""The updater's signatures and latest.json for a final release (E7-2, E7-7; docs/notes/e7-design.md section 6).

    python -I scripts/updater-sign.py sign <version> --key <path of the secret key> [--notes <text file>]
    python -I scripts/updater-sign.py verify <version>
    python -I scripts/updater-sign.py --self-test

`sign` is the owner's step, on the owner's machine, with the draft release `v<version>` made by release.yml. It
downloads the draft's two installers and SHA256SUMS, checks them and their attestations (made by release.yml from the tag),
asks for the key's password once (never shown, passed to tauri-cli in its environment alone), signs both installers with
`cargo tauri signer sign --app-version <version>`, checks both signatures with this script's own verifier against the
public key committed in crates/lpk-gui/tauri.conf.json, writes latest.json, and uploads the two `.sig` files and
latest.json to the draft. It publishes nothing, and refuses a release that is not a draft.

`verify` needs no key: it downloads the release's installers, `.sig` files and latest.json and makes the same checks. Run
it before publishing.

What the check requires is what the installed GUI requires (tauri-plugin-updater 2.14.1 with `requireSignedVersion`): a
prehashed minisign signature of the installer by the committed key, its global signature over the trusted comment, and
`version:<version>` in that comment; and the GUI's own rule that the URL is under the repository's release downloads.
The verifier is Ed25519 as RFC 8032 section 5.1 describes it, for public data only (verification has no secret to leak).
The standard library, `gh` (signed in) and, for `sign`, tauri-cli 2.12.4.
"""

import argparse
import base64
import datetime
import getpass
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
REPOSITORY = "Charon89/litepack"
PLATFORMS = {"windows-x86_64": "x64", "windows-aarch64": "arm64"}
FINAL = re.compile(r"\d+\.\d+\.\d+")
SUMS = "SHA256SUMS"
MANIFEST = "latest.json"


class Refused(Exception):
    """A check failed: nothing may be uploaded or published."""


# --- Ed25519 verification (RFC 8032, section 5.1) -------------------------------------------------

P = 2**255 - 19
L = 2**252 + 27742317777372353535851937790883648493
D = -121665 * pow(121666, P - 2, P) % P
SQRT_M1 = pow(2, (P - 1) // 4, P)


def _add(a, b):
    x1, y1, z1, t1 = a
    x2, y2, z2, t2 = b
    e = (y1 - x1) * (y2 - x2) % P
    f = (y1 + x1) * (y2 + x2) % P
    g = 2 * t1 * t2 * D % P
    h = 2 * z1 * z2 % P
    i, j, k, m = f - e, h - g, h + g, f + e
    return i * j % P, k * m % P, j * k % P, i * m % P


def _mul(n, point):
    out = (0, 1, 1, 0)
    while n:
        if n & 1:
            out = _add(out, point)
        point = _add(point, point)
        n >>= 1
    return out


def _same(a, b):
    return (a[0] * b[2] - b[0] * a[2]) % P == 0 and (a[1] * b[2] - b[1] * a[2]) % P == 0


def _decode_point(data):
    n = int.from_bytes(data, "little")
    sign, y = n >> 255, n & (2**255 - 1)
    if y >= P:
        raise Refused("a point is not encoded canonically")
    xx = (y * y - 1) * pow(D * y * y + 1, P - 2, P) % P
    x = pow(xx, (P + 3) // 8, P)
    if (x * x - xx) % P:
        x = x * SQRT_M1 % P
    if (x * x - xx) % P or (x == 0 and sign):
        raise Refused("a point is not on the curve")
    if x & 1 != sign:
        x = P - x
    return x, y, 1, x * y % P


def _encode_point(point):
    zi = pow(point[2], P - 2, P)
    x, y = point[0] * zi % P, point[1] * zi % P
    return (y | (x & 1) << 255).to_bytes(32, "little")


BASE_Y = 4 * pow(5, P - 2, P) % P
BASE = _decode_point(BASE_Y.to_bytes(32, "little"))


def _hash_scalar(*parts):
    return int.from_bytes(hashlib.sha512(b"".join(parts)).digest(), "little") % L


def ed25519_valid(public, message, signature):
    if len(public) != 32 or len(signature) != 64:
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= L:
        return False
    try:
        a, r = _decode_point(public), _decode_point(signature[:32])
    except Refused:
        return False
    if _same(_mul(8, a), (0, 1, 1, 0)):
        return False
    return _same(_mul(s, BASE), _add(r, _mul(_hash_scalar(signature[:32], public, message), a)))


# --- minisign, as Tauri wraps it (the whole text file in base64) ------------------------------------


def _base64(text, what):
    """Strict: only the canonical encoding, as the updater's decoder takes it."""
    try:
        raw = base64.b64decode(text, validate=True)
    except ValueError:
        raise Refused(f"{what} is not base64") from None
    if base64.b64encode(raw).decode("ascii") != text:
        raise Refused(f"{what} is not canonical base64")
    return raw


def _lines(text, what):
    """The lines of the text file in `text`, split at line feeds alone, as Rust's `lines` does."""
    try:
        inner = _base64(text.strip(), what).decode("utf-8")
    except UnicodeDecodeError:
        raise Refused(f"{what} is not a text file") from None
    return [line.removesuffix("\r") for line in inner.removesuffix("\n").split("\n")]


def _blob(line, size, what):
    raw = _base64(line, what)
    if len(raw) != size:
        raise Refused(f"{what} has {len(raw)} bytes, not {size}")
    return raw


def public_key(text):
    """(key id, Ed25519 public key) of tauri.conf.json's `pubkey`."""
    lines = _lines(text, "the updater's public key")
    if len(lines) < 2 or not lines[0].startswith("untrusted comment:"):
        raise Refused("the updater's public key is not a minisign public key")
    raw = _blob(lines[1], 42, "the updater's public key")
    if raw[:2] != b"Ed":
        raise Refused("the updater's public key is not an Ed25519 key")
    return raw[2:10], raw[10:]


def check_signature(data, sig_text, pubkey_text, version):
    """Raises Refused unless `sig_text` (a `.sig` file) signs `data` for `version` with the public key."""
    key_id, key = public_key(pubkey_text)
    lines = _lines(sig_text, "the signature")
    prefix = "trusted comment: "
    if len(lines) != 4 or not lines[0].startswith("untrusted comment:") or not lines[2].startswith(prefix):
        raise Refused("the signature is not a minisign signature")
    raw = _blob(lines[1], 74, "the signature")
    comment = lines[2][len(prefix):]
    global_sig = _blob(lines[3], 64, "the global signature")
    if raw[:2] != b"ED":
        raise Refused("the signature is not a prehashed minisign signature")
    if raw[2:10] != key_id:
        raise Refused("the signature was made with another key than the committed public key")
    if not ed25519_valid(key, hashlib.blake2b(data).digest(), raw[10:]):
        raise Refused("the signature does not match the file")
    if not ed25519_valid(key, raw[10:] + comment.encode("utf-8"), global_sig):
        raise Refused("the trusted comment is not signed")
    versions = [f[len("version:"):] for f in comment.split("\t") if f.startswith("version:")]
    if versions != [version]:
        raise Refused(f"the signature names version {versions}, not {version}")


# --- latest.json ----------------------------------------------------------------------------------


def installer(version, arch):
    return f"LitePack_{version}_{arch}-setup.exe"


def url(version, arch):
    return f"https://github.com/{REPOSITORY}/releases/download/v{version}/{installer(version, arch)}"


def manifest(version, notes, sigs, now):
    return {
        "version": version,
        "notes": notes,
        "pub_date": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "platforms": {p: {"url": url(version, a), "signature": sigs[a].strip()} for p, a in PLATFORMS.items()},
    }


def check_folder(folder, version, pubkey_text):
    """Every check of a folder holding SHA256SUMS, the installers, their .sig files and latest.json."""
    check_sums(folder, version)
    doc = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
    if set(doc) != {"version", "notes", "pub_date", "platforms"} or doc["version"] != version:
        raise Refused(f"{MANIFEST}'s fields or version are wrong")
    if not isinstance(doc["notes"], str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", doc["pub_date"]):
        raise Refused(f"{MANIFEST}'s notes or date are wrong")
    if set(doc["platforms"]) != set(PLATFORMS):
        raise Refused(f"{MANIFEST} names the platforms {sorted(doc['platforms'])}")
    for platform, arch in PLATFORMS.items():
        name = installer(version, arch)
        sig = (folder / f"{name}.sig").read_text(encoding="utf-8")
        entry = doc["platforms"][platform]
        if entry != {"url": url(version, arch), "signature": sig.strip()}:
            raise Refused(f"{MANIFEST}'s {platform} entry is not {name}'s URL and signature")
        check_signature((folder / name).read_bytes(), sig, pubkey_text, version)
        print(f"{name}: signed for {version} by the committed key; {MANIFEST}'s {platform} entry matches")


def check_sums(folder, version):
    listed = {}
    for line in (folder / SUMS).read_text(encoding="utf-8").splitlines():
        digest, _, name = line.partition("  ")
        listed[name] = digest
    for arch in PLATFORMS.values():
        name = installer(version, arch)
        if listed.get(name) != hashlib.sha256((folder / name).read_bytes()).hexdigest():
            raise Refused(f"{name} is not what {SUMS} lists")


# --- The release ----------------------------------------------------------------------------------


def run(*argv, env=None):
    """The command's stdout; its own message on a failure. The arguments never hold a secret."""
    done = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    if done.returncode:
        raise Refused(f"{' '.join(argv[:4])} failed ({done.returncode}): {done.stderr.strip()[-600:]}")
    return done.stdout


def release_state(version):
    text = run("gh", "release", "view", f"v{version}", "-R", REPOSITORY, "--json", "tagName,isDraft,isPrerelease")
    state = json.loads(text)
    if state["tagName"] != f"v{version}" or state["isPrerelease"]:
        raise Refused(f"v{version} is not a final release: {state}")
    return state


def download(version, folder, names):
    patterns = [x for n in names for x in ("-p", n)]
    run("gh", "release", "download", f"v{version}", "-R", REPOSITORY, "-D", str(folder), *patterns)
    missing = [n for n in names if not (folder / n).is_file()]
    if missing:
        raise Refused(f"the release has no {', '.join(missing)}")


def check_attestations(version, folder):
    for arch in PLATFORMS.values():
        name = installer(version, arch)
        run("gh", "attestation", "verify", str(folder / name), "--repo", REPOSITORY,
            "--signer-workflow", f"{REPOSITORY}/.github/workflows/release.yml", "--source-ref", f"refs/tags/v{version}")
        print(f"{name}: built and signed by release.yml from the tag v{version} (attestation verified)")


def committed_key():
    conf = json.loads((REPO / "crates/lpk-gui/tauri.conf.json").read_text(encoding="utf-8"))
    key = conf["plugins"]["updater"]["pubkey"]
    public_key(key)
    return key


def sign(version, key_path, notes):
    pubkey = committed_key()
    if not key_path.is_file():
        raise Refused(f"no key file at {key_path}")
    if not release_state(version)["isDraft"]:
        raise Refused(f"v{version} is published already: its updater files are not replaced")
    names = [installer(version, a) for a in PLATFORMS.values()]
    with tempfile.TemporaryDirectory(prefix="litepack-updater-") as tmp:
        folder = Path(tmp)
        download(version, folder, [*names, SUMS])
        check_sums(folder, version)
        check_attestations(version, folder)
        env = {k: v for k, v in os.environ.items() if not k.startswith("TAURI_")}
        env["TAURI_SIGNING_PRIVATE_KEY_PASSWORD"] = getpass.getpass("Password of the updater key: ")
        for name in names:
            run("cargo", "tauri", "signer", "sign", "-f", str(key_path), "--app-version", version, str(folder / name),
                env=env)
        del env
        sigs = {a: (folder / f"{installer(version, a)}.sig").read_text(encoding="utf-8") for a in PLATFORMS.values()}
        doc = manifest(version, notes, sigs, datetime.datetime.now(datetime.timezone.utc))
        (folder / MANIFEST).write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8", newline="\n")
        check_folder(folder, version, pubkey)
        run("gh", "release", "upload", f"v{version}", "-R", REPOSITORY, "--clobber",
            *(str(folder / f"{n}.sig") for n in names), str(folder / MANIFEST))
    print(f"uploaded the two .sig files and {MANIFEST} to the draft v{version}; nothing is published")


def verify(version):
    pubkey = committed_key()
    state = release_state(version)
    names = [installer(version, a) for a in PLATFORMS.values()]
    with tempfile.TemporaryDirectory(prefix="litepack-updater-") as tmp:
        folder = Path(tmp)
        download(version, folder, [*names, *(f"{n}.sig" for n in names), SUMS, MANIFEST])
        check_folder(folder, version, pubkey)
        check_attestations(version, folder)
    if not state["isDraft"]:
        latest = json.loads(run("gh", "api", f"repos/{REPOSITORY}/releases/latest"))["tag_name"]
        if latest != f"v{version}":
            raise Refused(f"the latest release is {latest}: installed copies read latest.json from there, not from v{version}")
    print(f"v{version} ({'draft' if state['isDraft'] else 'published as the latest release'}): the updater files are right")


# --- Self-test ------------------------------------------------------------------------------------

# RFC 8032 section 7.1, tests 1 to 3: public key, message, signature.
RFC8032 = [
    ("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a", "",
     "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e065224901555fb8821590a33bacc61e39701cf9b46b"
     "d25bf5f0595bbe24655141438e7a100b"),
    ("3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c", "72",
     "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da085ac1e43e15996e458f3613d0f11d8c"
     "387b2eaeb4302aeeb00d291612bb0c00"),
    ("fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025", "af82",
     "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac18ff9b538d16f290ae67f760984dc659"
     "4a7c15e9716ed28dc027beceea1ec40a"),
]
# A signature tauri-cli 2.12.4 made over b"hello" with --app-version 0.0.2 and a key made for this test alone and
# thrown away (public data only).
TAURI_KEY = ("untrusted comment: minisign public key: 8863A6C53D7E932E\n"
             "RWQuk349xaZjiJw6uGOjSavMoB/zVTNCxRp0rr+JIw/5NJ8YtaEHVNxv\n")
TAURI_SIG = ("untrusted comment: signature from tauri secret key\n"
             "RUQuk349xaZjiG0mgTvyrCB/W1IgjlWOobTHfVLKeOfCYgQGfML+fTAohr0N6S+t7LSnN2X8RQiVDcfXVPUL+gGgktg02S+qvAA=\n"
             "trusted comment: timestamp:1797994105\tfile:x.exe\tversion:0.0.2\n"
             "OjjPexooHqlgP8OLfJoiYK6unsqx7CHpnNJ8brf1Gq3STi1US69fLttFQP3p1ohbKFxl1+bo2/u7mrBUgt1AAw==\n")


def _wrap(text):
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


class _TestKey:
    """An Ed25519 key for the self-test's own signatures (never a real key: not constant-time)."""

    def __init__(self, seed):
        h = hashlib.sha512(seed).digest()
        self.a = (int.from_bytes(h[:32], "little") & ((1 << 254) - 8)) | (1 << 254)
        self.prefix, self.key_id = h[32:], hashlib.sha256(seed).digest()[:8]
        self.public = _encode_point(_mul(self.a, BASE))

    def raw(self, message):
        r = _hash_scalar(self.prefix, message)
        big_r = _encode_point(_mul(r, BASE))
        return big_r + ((r + _hash_scalar(big_r, self.public, message) * self.a) % L).to_bytes(32, "little")

    def pub_file(self):
        return _wrap("untrusted comment: test\n" + base64.b64encode(b"Ed" + self.key_id + self.public).decode() + "\n")

    def sig_file(self, data, version, alg=b"ED", comment=None, signed_comment=None):
        s = self.raw(hashlib.blake2b(data).digest() if alg == b"ED" else data)
        comment = f"timestamp:1\tfile:x\tversion:{version}" if comment is None else comment
        g = self.raw(s + (comment if signed_comment is None else signed_comment).encode())
        return _wrap(f"untrusted comment: t\n{base64.b64encode(alg + self.key_id + s).decode()}\n"
                     f"trusted comment: {comment}\n{base64.b64encode(g).decode()}\n")


def self_test():
    bad = 0

    def check(name, ok):
        nonlocal bad
        print(f"{'ok' if ok else 'FAILED'}: {name}")
        bad += not ok

    def refused(what, f, *args):
        try:
            f(*args)
        except Refused as e:
            return what in str(e)
        return False

    for i, (pub, msg, sig) in enumerate(RFC8032, 1):
        pub, msg, sig = bytes.fromhex(pub), bytes.fromhex(msg), bytes.fromhex(sig)
        check(f"RFC 8032 test {i} verifies", ed25519_valid(pub, msg, sig))
        check(f"RFC 8032 test {i} over another message fails", not ed25519_valid(pub, msg + b"x", sig))
        high = sig[:32] + (int.from_bytes(sig[32:], "little") + L).to_bytes(32, "little")
        check(f"RFC 8032 test {i} with S + L fails", not ed25519_valid(pub, msg, high))
    check("the identity as a public key verifies nothing",
          not ed25519_valid((1).to_bytes(32, "little"), b"m", (1).to_bytes(32, "little") + bytes(32)))

    check_signature(b"hello", _wrap(TAURI_SIG), _wrap(TAURI_KEY), "0.0.2")
    check("a signature tauri-cli made verifies", True)
    check("it does not verify another file",
          refused("does not match", check_signature, b"hellp", _wrap(TAURI_SIG), _wrap(TAURI_KEY), "0.0.2"))
    check("it is not another version's",
          refused("names version", check_signature, b"hello", _wrap(TAURI_SIG), _wrap(TAURI_KEY), "0.0.3"))
    check("its comment cannot be edited",
          refused("comment is not signed", check_signature, b"hello",
                  _wrap(TAURI_SIG.replace("version:0.0.2", "version:0.0.3")), _wrap(TAURI_KEY), "0.0.3"))

    spare = base64.b64encode(b"x").decode()  # "eA==": "eB==" decodes to the same byte
    check("base64 with spare bits set is refused", refused("canonical", _base64, spare.replace("A", "B"), "it"))
    check("a space inside the signature file is refused",
          refused("base64", check_signature, b"hello", _wrap(TAURI_SIG.replace("RUQuk3", " RUQuk3")), _wrap(TAURI_KEY),
                  "0.0.2"))

    key, other = _TestKey(b"1" * 32), _TestKey(b"2" * 32)
    check("another key's signature is refused",
          refused("another key", check_signature, b"d", other.sig_file(b"d", "1.0.0"), key.pub_file(), "1.0.0"))
    check("a signature that is not prehashed is refused",
          refused("prehashed", check_signature, b"d", key.sig_file(b"d", "1.0.0", alg=b"Ed"), key.pub_file(), "1.0.0"))
    check("a signature without a version is refused",
          refused("names version", check_signature, b"d", key.sig_file(b"d", "", comment="timestamp:1\tfile:x"),
                  key.pub_file(), "1.0.0"))
    check("a comment naming two versions is refused",
          refused("names version", check_signature, b"d",
                  key.sig_file(b"d", "", comment="version:1.0.0\tversion:2.0.0"), key.pub_file(), "1.0.0"))
    check("the placeholder key is refused",
          refused("public key", public_key, "E7-7 replaces this with the release signing public key"))

    with tempfile.TemporaryDirectory() as tmp:
        folder, v = Path(tmp), "1.2.3"
        files = {a: f"setup {a}".encode() for a in PLATFORMS.values()}
        for a, data in files.items():
            (folder / installer(v, a)).write_bytes(data)
            (folder / f"{installer(v, a)}.sig").write_text(key.sig_file(data, v), encoding="utf-8")
        (folder / SUMS).write_text("".join(f"{hashlib.sha256(d).hexdigest()}  {installer(v, a)}\n"
                                           for a, d in files.items()), encoding="utf-8")
        sigs = {a: (folder / f"{installer(v, a)}.sig").read_text(encoding="utf-8") for a in files}
        good = manifest(v, "notes", sigs, datetime.datetime(2026, 1, 2, 3, 4, 5))

        def with_manifest(edit):
            doc = json.loads(json.dumps(good))
            edit(doc)
            (folder / MANIFEST).write_text(json.dumps(doc), encoding="utf-8")
            check_folder(folder, v, key.pub_file())

        with_manifest(lambda d: None)
        check("a right folder passes", True)
        x64, arm = "windows-x86_64", "windows-aarch64"
        for name, what, edit in [
            ("another version", "version are wrong", lambda d: d.update(version="1.2.4")),
            ("a missing platform", "names the platforms", lambda d: d["platforms"].pop(arm)),
            ("a URL off the release", "entry is not",
             lambda d: d["platforms"][x64].update(url="https://example.com/x.exe")),
            ("the platforms swapped", "entry is not",
             lambda d: d.update(platforms={x64: good["platforms"][arm], arm: good["platforms"][x64]})),
            ("another installer's signature", "entry is not",
             lambda d: d["platforms"][x64].update(signature=good["platforms"][arm]["signature"])),
            ("an extra field", "fields", lambda d: d.update(extra=1)),
        ]:
            check(f"a manifest with {name} is refused", refused(what, with_manifest, edit))
        (folder / installer(v, "x64")).write_bytes(b"tampered")
        check("an installer SHA256SUMS does not list is refused", refused("is not what", with_manifest, lambda d: None))

    print(f"updater-sign self-test: {'passed' if not bad else f'{bad} FAILED'}")
    return 1 if bad else 0


def main():
    if sys.argv[1:] == ["--self-test"]:
        return self_test()
    ap = argparse.ArgumentParser(description="The updater's signatures and latest.json for a final release.")
    sub = ap.add_subparsers(dest="command", required=True)
    s = sub.add_parser("sign", help="sign the draft's installers and upload the signatures and latest.json to it")
    s.add_argument("version")
    s.add_argument("--key", required=True, type=Path, help="the updater's secret key file")
    s.add_argument("--notes", type=Path, help="a text file for the update notice (default: a link to the release page)")
    sub.add_parser("verify", help="check a release's updater files").add_argument("version")
    args = ap.parse_args()
    if not FINAL.fullmatch(args.version):
        ap.error("only a final version (MAJOR.MINOR.PATCH) has updater files")
    try:
        if args.command == "sign":
            notes = (args.notes.read_text(encoding="utf-8").strip() if args.notes
                     else f"What is new: https://github.com/{REPOSITORY}/releases/tag/v{args.version}")
            sign(args.version, args.key, notes)
        else:
            verify(args.version)
    except Refused as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        print(f"REFUSED: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
