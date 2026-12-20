"""E7-3 part 2a (release.yml's assemble job, rehearsal only): the root of a test signature's chain.

    python -I scripts/e7-test-root.py <signed PE> --expected <sha256 or empty> --out <root.cer>
    python -I scripts/e7-test-root.py --self-test

Public Trust Test certificates chain to a root Windows does not trust and Microsoft publishes none (docs/notes/e7-design.md
section 1), so a rehearsal reads the root from a signed file's own certificate table (PKCS#7 SignedData, `certificates`):
the self-signed certificate (issuer equal to subject). It prints that root's SHA-256 (of its DER) and common name, then
- `--expected` empty: exits 1 saying the controller must commit the SHA-256 as REHEARSAL_TEST_ROOT_SHA256 in
  scripts/release-identity.env (nothing is written);
- `--expected` different: exits 1, nothing written;
- `--expected` equal: writes the DER to --out, for the workflow to import into the runner's machine root store.
Nothing is imported here. The standard library only.
"""

import argparse
import hashlib
import struct
import sys
from pathlib import Path


def tlv(b, i):
    """(tag, content start, content end) of the DER element at b[i]."""
    tag = b[i]
    n = b[i + 1]
    j = i + 2
    if n & 0x80:
        k = n & 0x7F
        n = int.from_bytes(b[j:j + k], "big")
        j += k
    return tag, j, j + n


def children(b, start, end):
    i = start
    while i < end:
        tag, s, e = tlv(b, i)
        yield tag, i, s, e
        i = e


def security_blob(pe):
    if pe[:2] != b"MZ":
        raise SystemExit("e7-test-root: not a PE")
    off = struct.unpack_from("<I", pe, 60)[0]
    if pe[off:off + 4] != b"PE\0\0":
        raise SystemExit("e7-test-root: not a PE")
    magic = struct.unpack_from("<H", pe, off + 24)[0]
    dd = off + 24 + (112 if magic == 0x20B else 96)
    cert_off, cert_size = struct.unpack_from("<II", pe, dd + 4 * 8)
    if cert_off == 0 or cert_size < 8:
        raise SystemExit("e7-test-root: the file carries no signature")
    length = struct.unpack_from("<I", pe, cert_off)[0]
    return pe[cert_off + 8:cert_off + length]


def certificates(pkcs7):
    """The DER certificates of a PKCS#7 SignedData."""
    _, s, e = tlv(pkcs7, 0)  # ContentInfo
    kids = list(children(pkcs7, s, e))
    _, cs, ce = tlv(pkcs7, kids[1][1])  # [0] EXPLICIT content
    _, ss, se = tlv(pkcs7, cs)  # SignedData SEQUENCE
    for tag, i, s2, e2 in children(pkcs7, ss, se):
        if tag == 0xA0:  # certificates [0] IMPLICIT
            return [pkcs7[i2:e3] for _, i2, _, e3 in children(pkcs7, s2, e2)]
    raise SystemExit("e7-test-root: no certificates in the signature")


def issuer_subject(cert):
    _, s, e = tlv(cert, 0)
    _, ts, te = tlv(cert, s)  # tbsCertificate
    kids = list(children(cert, ts, te))
    if kids[0][0] == 0xA0:
        kids = kids[1:]
    # serial, signature algorithm, issuer, validity, subject
    issuer = cert[kids[2][1]:kids[2][3]]
    subject = cert[kids[4][1]:kids[4][3]]
    return issuer, subject


def common_name(name):
    """The CN of a DER Name, or '' (the value after OID 2.5.4.3)."""
    oid = bytes([0x06, 0x03, 0x55, 0x04, 0x03])
    i = name.find(oid)
    if i < 0:
        return ""
    _, s, e = tlv(name, i + len(oid))
    return name[s:e].decode("utf-8", "replace")


def roots(pe):
    return [c for c in certificates(security_blob(pe)) if issuer_subject(c)[0] == issuer_subject(c)[1]]


def main(argv):
    if argv == ["--self-test"]:
        return self_test()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("pe")
    ap.add_argument("--expected", default="")
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    found = roots(Path(a.pe).read_bytes())
    if len(found) != 1:
        print(f"e7-test-root: {len(found)} self-signed certificates in the chain, expected one", file=sys.stderr)
        return 1
    der = found[0]
    digest = hashlib.sha256(der).hexdigest()
    print(f"root: SHA-256 {digest}, subject CN {common_name(issuer_subject(der)[1])!r}")
    if not a.expected:
        print("e7-test-root: REHEARSAL_TEST_ROOT_SHA256 is empty; the controller must commit the SHA-256 above in "
              "scripts/release-identity.env", file=sys.stderr)
        return 1
    if digest != a.expected.lower():
        print(f"e7-test-root: the root is not the committed one ({a.expected})", file=sys.stderr)
        return 1
    Path(a.out).write_bytes(der)
    print(f"root written to {a.out}")
    return 0


def self_test():
    failures = []

    def ok(name, cond):
        print(f"{'ok' if cond else 'FAIL'}: {name}")
        if not cond:
            failures.append(name)

    def L(n):
        return bytes([n]) if n < 128 else bytes([0x81, n]) if n < 256 else bytes([0x82]) + n.to_bytes(2, "big")

    def T(tag, body):
        return bytes([tag]) + L(len(body)) + body

    def name(cn):
        return T(0x30, T(0x31, T(0x30, bytes([0x06, 0x03, 0x55, 0x04, 0x03]) + T(0x0C, cn.encode()))))

    def cert(issuer_cn, subject_cn):
        tbs = T(0x30, T(0xA0, T(0x02, b"\x02")) + T(0x02, b"\x01") + T(0x30, b"\x06\x01\x01") + name(issuer_cn)
                + T(0x30, b"\x17\x01a\x17\x01b") + name(subject_cn) + T(0x30, b"\x05\x00"))
        return T(0x30, tbs + T(0x30, b"\x05\x00") + T(0x03, b"\x00"))

    root, mid, leaf = cert("Test Root", "Test Root"), cert("Test Root", "Test Mid"), cert("Test Mid", "Leaf")
    signed_data = T(0x30, T(0x02, b"\x01") + T(0x31, b"") + T(0x30, b"") + T(0xA0, leaf + mid + root) + T(0x31, b""))
    p7 = T(0x30, T(0x06, b"\x01") + T(0xA0, signed_data))
    ok("the three certificates are found", len(certificates(p7)) == 3)
    found = [c for c in certificates(p7) if issuer_subject(c)[0] == issuer_subject(c)[1]]
    ok("the self-signed one is the root", found == [root] and common_name(issuer_subject(root)[1]) == "Test Root")
    # a minimal PE with the blob in its certificate table
    pe = bytearray(0x400)
    pe[0:2] = b"MZ"
    struct.pack_into("<I", pe, 60, 0x80)
    pe[0x80:0x84] = b"PE\0\0"
    struct.pack_into("<H", pe, 0x80 + 24, 0x20B)
    dd = 0x80 + 24 + 112
    blob = struct.pack("<IHH", 8 + len(p7), 0x200, 2) + p7
    struct.pack_into("<II", pe, dd + 32, 0x200, len(blob))
    pe[0x200:0x200 + len(blob)] = blob
    ok("roots() reads the blob of a PE", roots(bytes(pe)) == [root])
    import tempfile

    with tempfile.TemporaryDirectory() as t:
        f, out = Path(t) / "a.exe", Path(t) / "root.cer"
        f.write_bytes(bytes(pe))
        d = hashlib.sha256(root).hexdigest()
        ok("an empty expected value fails and writes nothing", main([str(f), "--out", str(out)]) == 1 and not out.exists())
        ok("a wrong expected value fails and writes nothing", main([str(f), "--expected", "0" * 64, "--out", str(out)]) == 1 and not out.exists())
        ok("the right expected value writes the root", main([str(f), "--expected", d, "--out", str(out)]) == 0 and out.read_bytes() == root)
    if failures:
        print(f"e7-test-root self-test: {len(failures)} failed", file=sys.stderr)
        return 1
    print("e7-test-root self-test: all passed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
