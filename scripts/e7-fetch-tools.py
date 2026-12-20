"""E7-3 part 2a (release.yml's tools job): fetch the signing tools at pinned versions and SHA-256.

    python -I scripts/e7-fetch-tools.py fetch --env scripts/release-tools.env --out <dir>
    python -I scripts/e7-fetch-tools.py --self-test

Downloads the Artifact Signing client and the Windows SDK build tools from NuGet, and NSIS and nsis_tauri_utils from
the URLs tauri-bundler pins, checks each download against the SHA-256 in the env file (the NSIS ones also against the
bundler's own SHA-1, and NSIS.exe's SHA-1 after extraction), and extracts under <dir>:
  signtool/  the x64 folder of the SDK build tools (signtool.exe and what it loads)
  dlib/      the x64 folder of the client package (Azure.CodeSigning.Dlib.dll and what it loads)
  NSIS/      nsis-<v>.zip's tree plus Plugins/x86-unicode/additional/nsis_tauri_utils.dll: the folder the bundler caches
             as %LOCALAPPDATA%\\tauri\\NSIS, complete, so that it downloads nothing
Nothing is run. Downloads carry a generic User-Agent. The standard library only.
"""

import hashlib
import os
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

UA = "litepack-release-ci"


def read_env(path):
    out = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k] = v
    return out


def nuget_url(pkg, version):
    p = pkg.lower()
    return f"https://api.nuget.org/v3-flatcontainer/{p}/{version}/{p}.{version}.nupkg"


# The largest package read (the SDK build tools are the biggest, well below this); a longer answer fails.
MAX_BYTES = 1024 * 1024 * 1024


def read_bounded(stream, what, limit=MAX_BYTES):
    data = stream.read(limit + 1)
    if len(data) > limit:
        raise SystemExit(f"e7-fetch-tools: {what}: more than {limit} bytes")
    return data


def download(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=300) as r:
        return read_bounded(r, url)


def check(data, what, sha256, sha1=None):
    got = hashlib.sha256(data).hexdigest()
    if got != sha256:
        raise SystemExit(f"e7-fetch-tools: {what}: SHA-256 {got}, pinned {sha256}")
    if sha1 and hashlib.sha1(data).hexdigest() != sha1:
        raise SystemExit(f"e7-fetch-tools: {what}: SHA-1 differs from the bundler's")
    print(f"e7-fetch-tools: {what}: {len(data)} bytes, SHA-256 {got}")


def extract(zbytes, prefix, dest, strip=True):
    """Extract the members under `prefix` (a '/'-separated folder inside the zip) into dest, flattened below prefix."""
    import io

    z = zipfile.ZipFile(io.BytesIO(zbytes))
    n = 0
    for info in z.infolist():
        name = info.filename
        if info.is_dir() or not name.startswith(prefix):
            continue
        if "\\" in name or ":" in name:
            raise SystemExit(f"e7-fetch-tools: unsafe member {name}")
        rel = PurePosixPath(name[len(prefix):])
        if rel.is_absolute() or ".." in rel.parts or not rel.parts:
            raise SystemExit(f"e7-fetch-tools: unsafe member {name}")
        target = Path(dest).joinpath(*rel.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(z.read(info))
        n += 1
    if n == 0:
        raise SystemExit(f"e7-fetch-tools: no member under {prefix}")
    print(f"e7-fetch-tools: {n} files into {dest}")


def fetch(env, out, get=download):
    out = Path(out)
    v = env["ARTIFACT_SIGNING_CLIENT_VERSION"]
    data = get(nuget_url("Microsoft.ArtifactSigning.Client", v))
    check(data, f"Microsoft.ArtifactSigning.Client {v}", env["ARTIFACT_SIGNING_CLIENT_SHA256"])
    extract(data, "bin/x64/", out / "dlib")
    v = env["SDK_BUILDTOOLS_VERSION"]
    data = get(nuget_url("Microsoft.Windows.SDK.BuildTools", v))
    check(data, f"Microsoft.Windows.SDK.BuildTools {v}", env["SDK_BUILDTOOLS_SHA256"])
    major = ".".join(v.split(".")[:3])  # 10.0.28000.3231 -> the folder 10.0.28000.0
    extract(data, f"bin/{major}.0/x64/", out / "signtool")
    v = env["NSIS_VERSION"]
    data = get(f"https://github.com/tauri-apps/binary-releases/releases/download/nsis-{v}/nsis-{v}.zip")
    check(data, f"nsis-{v}.zip", env["NSIS_ZIP_SHA256"], env["NSIS_ZIP_SHA1"])
    extract(data, f"nsis-{v}/", out / "NSIS")
    exe = (out / "NSIS" / "NSIS.exe").read_bytes()
    if hashlib.sha1(exe).hexdigest() != env["NSIS_EXE_SHA1"]:
        raise SystemExit("e7-fetch-tools: NSIS.exe's SHA-1 is not the bundler's")
    u = env["NSIS_TAURI_UTILS_VERSION"]
    data = get(f"https://github.com/tauri-apps/nsis-tauri-utils/releases/download/nsis_tauri_utils-v{u}/nsis_tauri_utils.dll")
    check(data, f"nsis_tauri_utils {u}", env["NSIS_TAURI_UTILS_SHA256"], env["NSIS_TAURI_UTILS_SHA1"])
    target = out / "NSIS" / "Plugins" / "x86-unicode" / "additional"
    target.mkdir(parents=True, exist_ok=True)
    (target / "nsis_tauri_utils.dll").write_bytes(data)
    for must in ("signtool/signtool.exe", "dlib/Azure.CodeSigning.Dlib.dll", "NSIS/makensis.exe"):
        if not (out / must).is_file():
            raise SystemExit(f"e7-fetch-tools: {must} missing after extraction")


def self_test():
    import io

    failures = []

    def ok(name, cond):
        print(f"{'ok' if cond else 'FAIL'}: {name}")
        if not cond:
            failures.append(name)

    def zipped(members):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            for n, d in members.items():
                info = zipfile.ZipInfo("x")
                info.filename = n  # not through the constructor, which turns os.sep into '/'
                z.writestr(info, d)
        return b.getvalue()

    ok("nuget url is lower case", nuget_url("A.B", "1.0") == "https://api.nuget.org/v3-flatcontainer/a.b/1.0/a.b.1.0.nupkg")
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        z = zipped({"bin/x64/a.dll": b"a", "bin/x64/sub/b.dll": b"b", "other/c": b"c"})
        extract(z, "bin/x64/", t / "d")
        ok("extract keeps the tree below the prefix", (t / "d/a.dll").read_bytes() == b"a" and (t / "d/sub/b.dll").is_file())
        ok("extract skips other members", not (t / "d/c").exists())
        try:
            extract(zipped({"bin/x64/../../x": b"x"}), "bin/x64/", t / "e")
            ok("a traversing member is refused", False)
        except SystemExit:
            ok("a traversing member is refused", True)
        # Python's zip reader turns os.sep into '/' itself, so a backslash reaches the check only where os.sep is '/'.
        bad_names = ("bin/x64/C:evil.dll", "bin/x64/s:ream") + (("bin/x64/a\\b.dll",) if os.sep == "/" else ())
        for bad in bad_names:
            try:
                extract(zipped({bad: b"x"}), "bin/x64/", t / "f")
                ok(f"a member named {bad!r} is refused", False)
            except SystemExit:
                ok(f"a member named {bad!r} is refused", True)
        ok("a read at the limit passes", read_bounded(io.BytesIO(b"abcd"), "x", 4) == b"abcd")
        try:
            read_bounded(io.BytesIO(b"abcde"), "x", 4)
            ok("a read above the limit is refused", False)
        except SystemExit:
            ok("a read above the limit is refused", True)
        try:
            check(b"abc", "x", "0" * 64)
            ok("a wrong SHA-256 is refused", False)
        except SystemExit:
            ok("a wrong SHA-256 is refused", True)
        data = b"abc"
        check(data, "x", hashlib.sha256(data).hexdigest(), hashlib.sha1(data).hexdigest())
        nsis = zipped({"nsis-1/NSIS.exe": b"exe", "nsis-1/makensis.exe": b"m"})
        sdk = zipped({"bin/10.0.1.0/x64/signtool.exe": b"s"})
        dl = zipped({"bin/x64/Azure.CodeSigning.Dlib.dll": b"d"})
        env = {
            "ARTIFACT_SIGNING_CLIENT_VERSION": "1", "ARTIFACT_SIGNING_CLIENT_SHA256": hashlib.sha256(dl).hexdigest(),
            "SDK_BUILDTOOLS_VERSION": "10.0.1.5", "SDK_BUILDTOOLS_SHA256": hashlib.sha256(sdk).hexdigest(),
            "NSIS_VERSION": "1", "NSIS_ZIP_SHA256": hashlib.sha256(nsis).hexdigest(),
            "NSIS_ZIP_SHA1": hashlib.sha1(nsis).hexdigest(), "NSIS_EXE_SHA1": hashlib.sha1(b"exe").hexdigest(),
            "NSIS_TAURI_UTILS_VERSION": "2", "NSIS_TAURI_UTILS_SHA256": hashlib.sha256(b"u").hexdigest(),
            "NSIS_TAURI_UTILS_SHA1": hashlib.sha1(b"u").hexdigest(),
        }

        def get(url):
            if "microsoft.artifactsigning.client" in url:
                return dl
            if "microsoft.windows.sdk.buildtools" in url:
                return sdk
            return nsis if url.endswith(".zip") else b"u"

        fetch(env, t / "out", get)
        ok("fetch lays out signtool, dlib and NSIS", (t / "out/signtool/signtool.exe").is_file()
           and (t / "out/dlib/Azure.CodeSigning.Dlib.dll").is_file()
           and (t / "out/NSIS/Plugins/x86-unicode/additional/nsis_tauri_utils.dll").read_bytes() == b"u")
        env["SDK_BUILDTOOLS_SHA256"] = "0" * 64
        try:
            fetch(env, t / "out2", get)
            ok("a changed package is refused", False)
        except SystemExit:
            ok("a changed package is refused", True)
    env = read_env(Path(__file__).resolve().parent / "release-tools.env")
    ok("the real env file has every pin", all(len(env.get(k, "")) in (40, 64) for k in env if k.endswith(("SHA256", "SHA1"))) and "NSIS_ZIP_SHA256" in env)
    if failures:
        print(f"e7-fetch-tools self-test: {len(failures)} failed", file=sys.stderr)
        return 1
    print("e7-fetch-tools self-test: all passed")
    return 0


def main(argv):
    if argv == ["--self-test"]:
        return self_test()
    if len(argv) == 5 and argv[0] == "fetch" and argv[1] == "--env" and argv[3] == "--out":
        fetch(read_env(argv[2]), argv[4])
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
