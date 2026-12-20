"""E7-2 (release.yml's preflight job): the checks before anything is built.

    python -I scripts/e7-preflight.py version [--repo <root>]
    python -I scripts/e7-preflight.py workflow <file>
    python -I scripts/e7-preflight.py identity [--repo <root>]
    python -I scripts/e7-preflight.py release --ref <ref> --version <v> [--repo <root>]
    python -I scripts/e7-preflight.py --self-test

`version`: the workspace version (Cargo.toml's `[workspace.package] version`) agrees with workers/Cargo.toml's, with
crates/lpk-gui/tauri.conf.json's `version` and with the shell folder `shell/<v>/` of the NSIS overlay
(crates/lpk-gui/tauri.nsis.conf.json). Prints `version: <v>`, then whether a release could be published:
`releasable: no (unsigned; the updater key is a placeholder)` while tauri.conf.json's updater `pubkey` is the
placeholder string crates/lpk-gui/src/update.rs names as PLACEHOLDER_KEY (the GUI's update gate treats it as "off").
Part 1 of E7-2 signs nothing, so this part never prints `releasable: yes`.

`workflow`: every `uses:` is `owner/repo[/path]@<40 hex>` with the tag in a trailing comment (`# v6.0.0`); the
top-level `permissions:` is `contents: read` and nothing else (and so is any job's own `permissions:`); no
`environment:` key, no `secrets.` and no `id-token` on any (non-comment) line, with one exception (E7-3 part 2b-1):
the signing job `sign` may hold the environment expression
`${{ needs.preflight.outputs.mode == 'rehearsal' && 'rehearsal' || '' }}` and nothing else (the `release` environment
is part 2b-2's), `secrets.` references to the six Azure and Artifact Signing names of SIGNING_SECRETS, and the
permissions `contents: read` with `id-token: write`. On release.yml it also requires:
the `preflight` job's output `mode: ${{ steps.mode.outputs.mode }}` and a step `id: mode`; `sign`'s own line
`if: ${{ needs.preflight.outputs.mode == 'rehearsal' }}`; no `github.event_name` in any job but `preflight` (the mode is
keyed once, there); every step that mentions `e7-test-root.py` has the line `if: needs.preflight.outputs.mode ==
'rehearsal'`; the rehearsal identity file appears only on a `rehearsal) identity=...;;` line of a step that has
`case "$MODE" in` and `MODE: ${{ needs.preflight.outputs.mode }}`; every verifier call with `--identity` passes
`--mode "$MODE"`; and `--allow-unpinned` appears nowhere. A small line-based reader, not a
YAML parser (the standard library has none, and the rules are about lines): it reads keys by their indentation and
does not follow anchors, flow mappings or multi-document files, which release.yml does not use.

E7-3 part 2b-2 widens that, and pins the rest of the release path (the rules are lines, not YAML):
- `on:` is exactly `pull_request`, `push` and `workflow_dispatch`, and the only `tags:` is `tags: ["v*"]` under `push`.
- the mode step (the ref first: a `v*` tag with `push` is `release`, a `v*` tag with any other event and any other tag
  exit 1; a branch is `unsigned` or `rehearsal` as before) and the preflight's tag step are committed text here, and
  the self-test runs the mode step under bash over a table of (event, ref) pairs.
- `sign`'s `if:` and `environment:` lines (the `release` and `rehearsal` environments, nothing else), `attest`'s and
  `draft`'s `if:` lines (release mode, every gate job `success`), each job's permissions from a closed table: `sign`
  `contents: read` + `id-token: write`; `attest` those and `attestations: write`; `draft` `contents: write`; every other
  job `contents: read`. `actions/attest` only in `attest` (whose `uses:` are `download-artifact` and `attest`), `azure/login`
  only in `sign`; `gh release` only in `draft`, as `create` (with `--draft`, `--verify-tag` and `--latest=false`) and
  `view`, never `edit`, `upload`, `delete` or `--draft=false`.
- both identity files are chosen only on their `case "$MODE"` lines; every verifier call but `reconcile`, `--self-test`
  and `uninstaller-check` passes `--mode "$MODE"`; no `selftest`, `--subject`, `--issuer` or `--eku` anywhere (N1); an
  assignment to `mode` by any form (`read`, `export`, `declare`, `local`, `printf -v`, `+=`, a write to `GITHUB_OUTPUT`
  or `GITHUB_ENV`) outside the mode step fails (N4).

`identity`: the production pins of scripts/signing-identity.json are complete and are not the rehearsal's (subject with the
CN of PRODUCTION_CN in scripts/release-identity.env, a 64-hex root that is not the test root, an issuer or issuer pattern,
the closed EKU set holding the code signing OID, the Public Trust marker 1.3.6.1.4.1.311.97.1.0 and exactly one other
1.3.6.1.4.1.311.97.* profile OID that is not the rehearsal's, and not the Test profile's 1.3.6.1.4.1.311.10.3.13).
`release`: what the tag run checks in its first minute: the version is `MAJOR.MINOR.PATCH` or `MAJOR.MINOR.PATCH-rc.N`,
the ref is `refs/tags/v<version>`, the identity above, and a final version (no `-`) has a real updater key.

Each check exits 1 naming every failure. The standard library only (tomllib: Python 3.11 or later).
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

PLACEHOLDER_RE = re.compile(r'pub const PLACEHOLDER_KEY: &str = "([^"]*)";')
USES_RE = re.compile(r"^\s*(?:-\s+)?uses:\s*(?P<value>[^\s#]+)\s*(?:#\s*(?P<comment>.*))?$")
PINNED_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_./-]+)?@[0-9a-f]{40}$")
TAG_RE = re.compile(r"^v\d+(?:\.\d+)*\S*$")
SIGNING_JOB = "sign"
ATTEST_JOB = "attest"
DRAFT_JOB = "draft"
MODE_JOB = "preflight"
SIGNING_ENVIRONMENT = ("environment: ${{ needs.preflight.outputs.mode == 'release' && 'release' || "
                       "needs.preflight.outputs.mode == 'rehearsal' && 'rehearsal' || '' }}")
SIGNING_IF = "if: ${{ needs.preflight.outputs.mode == 'rehearsal' || needs.preflight.outputs.mode == 'release' }}"
GATE_JOBS = ["assemble", "smoke-x64", "smoke-arm64", "verify-x64", "verify-arm64", "install-arm64", "refuse-arm64-on-x64"]


def gate_if(extra=(), first=("preflight",)):
    return ("if: ${{ !cancelled() && needs.preflight.outputs.mode == 'release' && "
            + " && ".join(f"needs.{j}.result == 'success'" for j in list(first) + GATE_JOBS + list(extra)) + " }}")


JOB_IF = {SIGNING_JOB: SIGNING_IF, ATTEST_JOB: gate_if(first=("preflight", "build-x64", "build-arm64")),
          DRAFT_JOB: gate_if([ATTEST_JOB])}
SIGN_LINE = "SIGN: ${{ needs.preflight.outputs.mode != 'unsigned' && '1' || '0' }}"
SIGN_JOBS = ["package", "assemble", "verify-x64", "verify-arm64"]
RETENTION_RE = re.compile(r"^retention-days: \$\{\{ needs\.preflight\.outputs\.mode == 'release' && 1 \|\| \d+ \}\}$")
UNCHECKED_RE = re.compile(r"\|\|\s*(true|:|exit\s+0)\b|\bset\s+\+e\b|continue-on-error")
FALSE_IF_RE = re.compile(r"^(- )?if:\s*(\$\{\{\s*)?(false|0|''|\"\")\s*(\}\})?$")
# Each job's own `permissions:` block, closed; a job not named here has `contents: read` (a block is optional there).
PERMISSIONS = {
    SIGNING_JOB: ["contents: read", "id-token: write"],
    ATTEST_JOB: ["attestations: write", "contents: read", "id-token: write"],
    DRAFT_JOB: ["contents: write"],
}
MODE_OUTPUT = "mode: ${{ steps.mode.outputs.mode }}"
REHEARSAL_IF = "if: needs.preflight.outputs.mode == 'rehearsal'"
MODE_ENV = "MODE: ${{ needs.preflight.outputs.mode }}"
IDENTITY_LINES = {
    "signing-identity-rehearsal.json": re.compile(r"^rehearsal\) identity=scripts/signing-identity-rehearsal\.json ;;$"),
    "signing-identity.json": re.compile(r"^release\) identity=scripts/signing-identity\.json ;;$"),
}
SIGNING_SECRETS = {"AZURE_CLIENT_ID", "AZURE_TENANT_ID", "AZURE_SUBSCRIPTION_ID", "ARTIFACT_SIGNING_ENDPOINT",
                   "ARTIFACT_SIGNING_ACCOUNT", "ARTIFACT_SIGNING_PROFILE"}
# The mode step and the tag step, as the workflow has them (six spaces of indentation): their text is committed here, so
# no edit of a body passes; the self-test also runs the mode step's script over a table of events and refs.
MODE_STEP_YAML = """\
      - name: The mode (unsigned | rehearsal | release)
        id: mode
        env:
          EVENT: ${{ github.event_name }}
          REF: ${{ github.ref }}
        run: |
          set -euo pipefail
          case "$REF" in
            refs/tags/v*) if [ "$EVENT" = push ]; then mode=release; else echo "a v* tag with the event $EVENT"; exit 1; fi ;;
            refs/tags/*) echo "no mode for the tag $REF"; exit 1 ;;
            *) case "$EVENT" in
              push|pull_request) mode=unsigned ;;
              workflow_dispatch) mode=rehearsal ;;
              *) echo "no mode for the event $EVENT"; exit 1 ;;
            esac ;;
          esac
          echo "mode: $mode (event $EVENT)"
          echo "mode=$mode" >> "$GITHUB_OUTPUT"
"""
RELEASE_STEP_YAML = """\
      - name: The release checks (a v* tag only)
        if: steps.mode.outputs.mode == 'release'
        env:
          REF: ${{ github.ref }}
          SHA: ${{ github.sha }}
          VERSION: ${{ steps.version.outputs.version }}
        run: |
          set -euo pipefail
          python -I scripts/e7-preflight.py release --ref "$REF" --version "$VERSION"
          test "$(git rev-parse "$REF^{commit}")" = "$SHA"
          git rev-list --first-parent origin/main > "$RUNNER_TEMP/main-first-parent.txt"
          grep -Fxq "$SHA" "$RUNNER_TEMP/main-first-parent.txt" || { echo "$SHA is not on origin/main's first-parent history"; exit 1; }
          echo "release checks passed: $REF is $SHA on main, version $VERSION"
"""
# The whole `draft` job (the only job with `contents: write`, no gh token job-wide, two checked-out-free steps that call
# gh): committed text, compared line for line, so no step, action, env, flag or command can be added or removed.
DRAFT_JOB_YAML = r"""
  draft:
    name: draft release (ubuntu-24.04)
    needs: [preflight, assemble, smoke-x64, smoke-arm64, verify-x64, verify-arm64, install-arm64, refuse-arm64-on-x64, attest]
    if: ${{ !cancelled() && needs.preflight.outputs.mode == 'release' && needs.preflight.result == 'success' && needs.assemble.result == 'success' && needs.smoke-x64.result == 'success' && needs.smoke-arm64.result == 'success' && needs.verify-x64.result == 'success' && needs.verify-arm64.result == 'success' && needs.install-arm64.result == 'success' && needs.refuse-arm64-on-x64.result == 'success' && needs.attest.result == 'success' }}
    runs-on: ubuntu-24.04
    timeout-minutes: 15
    permissions:
      contents: write
    env:
      VERSION: ${{ needs.preflight.outputs.version }}
      SUMS: ${{ needs.assemble.outputs.sums }}
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false
      - uses: actions/download-artifact@37930b1c2abaa49bbe596cd826c3c89aef350131 # v7.0.0
        with:
          name: release-assets
          path: ${{ runner.temp }}/assets
      - name: The assets against assemble's SHA256SUMS hash, SHA256SUMS and the expected names
        run: |
          set -euo pipefail
          A="$RUNNER_TEMP/assets"
          test -n "$SUMS"
          test "$(sha256sum "$A/SHA256SUMS" | cut -d ' ' -f 1)" = "$SUMS" || { echo "SHA256SUMS is not assemble's"; exit 1; }
          (cd "$A" && sha256sum -c SHA256SUMS)
          python3 -I scripts/e7-assets.py check --version "$VERSION" "$A"
      - name: Create the draft release
        env:
          GH_TOKEN: ${{ github.token }}
        run: |
          set -euo pipefail
          A="$RUNNER_TEMP/assets"
          flags=(--draft --verify-tag --latest=false)
          case "$VERSION" in *-*) flags+=(--prerelease) ;; esac
          printf 'LitePack %s\n\nA draft, made by the Release workflow from the tag v%s. Nothing here is published: the owner publishes after the checks of docs/RELEASING.md. Verify a download with: gh attestation verify <file> --repo Charon89/litepack\n' "$VERSION" "$VERSION" > "$RUNNER_TEMP/notes.md"
          python3 -I scripts/e7-assets.py expected --version "$VERSION" > "$RUNNER_TEMP/names.txt"
          mapfile -t files < <(sed "s#^#$A/#" "$RUNNER_TEMP/names.txt")
          test "${#files[@]}" = 7
          gh release create "v$VERSION" "${flags[@]}" --title "LitePack $VERSION" --notes-file "$RUNNER_TEMP/notes.md" "${files[@]}" "$A/SHA256SUMS"
      - name: The draft, read back
        env:
          GH_TOKEN: ${{ github.token }}
        run: |
          set -euo pipefail
          gh release view "v$VERSION" --json tagName,isDraft,isPrerelease,assets > "$RUNNER_TEMP/release.json"
          python3 -I scripts/e7-assets.py draft-check --version "$VERSION" "$RUNNER_TEMP/release.json"
"""
# assemble's verifier step (the check that every signature in the release assets is the pinned identity's).
VERIFY_STEP_YAML = r"""
      - name: Signatures reconciled with the ledgers, and every signature verified
        if: env.SIGN == '1'
        env:
          MODE: ${{ needs.preflight.outputs.mode }}
        run: |
          set -euo pipefail
          python -I scripts/e7-verify-signatures.py --self-test
          case "$MODE" in
            rehearsal) identity=scripts/signing-identity-rehearsal.json ;;
            release) identity=scripts/signing-identity.json ;;
            *) echo "no signing identity for the mode $MODE"; exit 1 ;;
          esac
          cat "$T/signed-x64/signed.sha256" "$T/signed-arm64/signed.sha256" > "$T/signed-all.sha256"
          args=()
          for arch in x64 arm64; do
            out="$T/unp-$arch"
            "$SZ" x -y -o"$out" "$T/assets/LitePack_${VERSION}_${arch}-setup.exe" > /dev/null
            mapfile -t u < <(find "$out" -maxdepth 1 -iname uninstall.exe)
            test "${#u[@]}" = 1 || { echo "$arch: expected one uninstall.exe in the installer: ${u[*]}"; exit 1; }
            h="$(sha256sum "${u[0]}" | cut -d ' ' -f 1)"
            echo "$arch: uninstall.exe extracted by 7-Zip: SHA-256 $h"
            args+=(--ledger "$arch=$T/signed-$arch/ledger.tsv" --asset "$arch=$T/assets/LitePack_${VERSION}_${arch}-setup.exe" --uninstaller "$arch=$h")
          done
          python -I scripts/e7-verify-signatures.py reconcile --signed "$T/signed-all.sha256" \
            --inputs "$T/unsigned-x64/unsigned.sha256" --inputs "$T/unsigned-arm64/unsigned.sha256" \
            --inputs "$T/tools/signable.sha256" "${args[@]}"
          # modern-wizard.bmp: NSIS Modern UI's wizard bitmap (Contrib/Graphics/Wizard/win.bmp of the pinned NSIS, which
          # the Modern UI copies to $PLUGINSDIR\modern-wizard.bmp), allowed only with the SHA-256 that tools.sha256
          # lists for it; the verifier still checks by content that it is neither a PE nor an archive.
          bmp="$(grep -E ' \*?NSIS/Contrib/Graphics/Wizard/win\.bmp$' "$T/tools/tools.sha256" | cut -d ' ' -f 1)"
          test "$(printf '%s\n' "$bmp" | grep -cE '^[0-9a-f]{64}$')" = 1 || { echo "no single SHA-256 for NSIS's win.bmp on tools.sha256"; exit 1; }
          echo "modern-wizard.bmp is allowed only with SHA-256 $bmp (NSIS/Contrib/Graphics/Wizard/win.bmp on tools.sha256)"
          python -I scripts/e7-verify-signatures.py "$T/assets" --signed "x64=$T/signed-x64/signed.sha256" \
            --signed "arm64=$T/signed-arm64/signed.sha256" --identity "$identity" --mode "$MODE" \
            --allow-file "modern-wizard.bmp=$bmp" \
            --version "$VERSION" --signtool "$T/tools/signtool/signtool.exe" --sevenzip "$SZ"
"""
MODE_STEP = [l.strip() for l in MODE_STEP_YAML.splitlines() if l.strip()]
RELEASE_STEP = [l.strip() for l in RELEASE_STEP_YAML.splitlines() if l.strip()]
# Anything that trusts the test root belongs to the rehearsal mode, wherever it appears.
TEST_ROOT_WORDS = re.compile(r"e7-test-root\.py|Import-Certificate|LocalMachine[\\/]Root|test-root\.cer|certutil", re.I)
# N4: every way of setting `mode`/`MODE`: a plain or `+=` assignment (also after a quote, as in `echo "MODE=x" >> $GITHUB_ENV`),
# the shell builtins that assign (`read`, `export`, `declare`, `typeset`, `local`, `readonly`, `printf -v`, `mapfile`), and a
# `mode=`/`MODE=` written to the step output or environment file.
MODE_ASSIGN = re.compile(r"(^|[\s;(&|\"'])(mode|MODE)\+?=")
MODE_BUILTIN = re.compile(r"\b(read|export|declare|typeset|local|readonly|mapfile|readarray|printf\s+-v)\b[^\n;|&]*\b(mode|MODE)\b"
                          r"|\bfor\s+(mode|MODE)\s+in\b|\$\{(mode|MODE):?[=+]|\beval\b")
N1_WORDS = re.compile(r"selftest|--subject\b|--issuer\b|--eku\b")
FORBIDDEN = [
    (re.compile(r"(^|[^A-Za-z0-9_-])environment\s*:"), "an `environment:` key"),
    (re.compile(r"\bsecrets\b"), "`secrets`"),
    (re.compile(r"id-token"), "`id-token`"),
]
PRODUCTION_PROFILE_EKU = "1.3.6.1.4.1.311.97."
PUBLIC_TRUST_MARKER = "1.3.6.1.4.1.311.97.1.0"
CODE_SIGNING_EKU = "1.3.6.1.5.5.7.3.3"
TEST_PROFILE_EKU = "1.3.6.1.4.1.311.10.3.13"
RELEASE_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(-rc\.\d+)?$")


def workspace_version(path):
    with open(path, "rb") as f:
        return tomllib.load(f)["workspace"]["package"]["version"]


def check_version(repo):
    """(lines to print, errors)."""
    errors = []
    v = workspace_version(repo / "Cargo.toml")
    workers = workspace_version(repo / "workers" / "Cargo.toml")
    if workers != v:
        errors.append(f"workers/Cargo.toml's version is {workers}, the workspace's is {v}")
    gui = repo / "crates" / "lpk-gui"
    conf = json.loads((gui / "tauri.conf.json").read_text(encoding="utf-8"))
    if conf.get("version") != v:
        errors.append(f"tauri.conf.json's version is {conf.get('version')}, the workspace's is {v}")
    nsis = json.loads((gui / "tauri.nsis.conf.json").read_text(encoding="utf-8"))
    shell = [d for d in nsis["bundle"]["resources"].values() if d.startswith("shell/")]
    if shell != [f"shell/{v}/lpk_shell.dll"]:
        errors.append(f"tauri.nsis.conf.json's shell destinations are {shell}, expected shell/{v}/lpk_shell.dll")
    m = PLACEHOLDER_RE.search((gui / "src" / "update.rs").read_text(encoding="utf-8"))
    if not m:
        errors.append("crates/lpk-gui/src/update.rs names no PLACEHOLDER_KEY")
    key = conf.get("plugins", {}).get("updater", {}).get("pubkey")
    if m and key == m.group(1):
        why = "unsigned; the updater key is a placeholder"
    else:
        why = "unsigned"
    return [f"version: {v}", f"releasable: no ({why})"], errors


def placeholder_key(repo):
    """True when tauri.conf.json's updater key is update.rs's PLACEHOLDER_KEY (or there is none to compare)."""
    gui = repo / "crates" / "lpk-gui"
    m = PLACEHOLDER_RE.search((gui / "src" / "update.rs").read_text(encoding="utf-8"))
    conf = json.loads((gui / "tauri.conf.json").read_text(encoding="utf-8"))
    key = conf.get("plugins", {}).get("updater", {}).get("pubkey")
    return (not key) or (m is not None and key == m.group(1))


def env_value(repo, name):
    for line in (repo / "scripts" / "release-identity.env").read_text(encoding="utf-8").splitlines():
        k, _, v = line.partition("=")
        if k == name:
            return v.strip()
    return ""


def common_name(dn):
    for rdn in re.split(r",\s*", dn):
        if rdn.startswith("CN="):
            return rdn[3:]
    return ""


def check_identity(repo):
    """([lines], [errors]): scripts/signing-identity.json is the complete production pin and not the rehearsal's."""
    errors = []
    prod = json.loads((repo / "scripts" / "signing-identity.json").read_text(encoding="utf-8"))
    reh = json.loads((repo / "scripts" / "signing-identity-rehearsal.json").read_text(encoding="utf-8"))
    cn = env_value(repo, "PRODUCTION_CN")
    subject = (prod.get("subject") or "").strip()
    if not subject:
        errors.append("signing-identity.json: the subject is empty")
    elif not cn or common_name(subject) != cn:
        errors.append(f"signing-identity.json: the subject's CN {common_name(subject)!r} is not PRODUCTION_CN {cn!r}")
    elif subject == reh.get("subject"):
        errors.append("signing-identity.json: the subject is the rehearsal's")
    root = (prod.get("root_sha256") or "").strip().lower()
    test_root = env_value(repo, "REHEARSAL_TEST_ROOT_SHA256").lower()
    if not re.fullmatch(r"[0-9a-f]{64}", root):
        errors.append("signing-identity.json: root_sha256 is not 64 hex digits")
    elif root in (test_root, (reh.get("root_sha256") or "").lower()):
        errors.append("signing-identity.json: root_sha256 is the test root")
    issuer, pattern = (prod.get("issuer") or "").strip(), (prod.get("issuer_pattern") or "").strip()
    if not (issuer or pattern):
        errors.append("signing-identity.json: neither issuer nor issuer_pattern is pinned")
    if pattern:
        try:
            re.compile(pattern)
        except re.error as e:
            errors.append(f"signing-identity.json: issuer_pattern is not a regular expression: {e}")
        if issuer and not re.fullmatch(pattern, issuer):
            errors.append("signing-identity.json: issuer does not match issuer_pattern")
    ekus = [str(x).strip() for x in (prod.get("ekus") or [])]
    profile = [e for e in ekus if e.startswith(PRODUCTION_PROFILE_EKU) and e != PUBLIC_TRUST_MARKER]
    reh_profile = {e for e in reh.get("ekus", []) if e.startswith(PRODUCTION_PROFILE_EKU) and e != PUBLIC_TRUST_MARKER}
    if len(set(ekus)) != len(ekus):
        errors.append("signing-identity.json: an EKU is listed twice")
    for need in (CODE_SIGNING_EKU, PUBLIC_TRUST_MARKER):
        if need not in ekus:
            errors.append(f"signing-identity.json: the closed EKU set lacks {need}")
    if len(profile) != 1:
        errors.append(f"signing-identity.json: expected exactly one {PRODUCTION_PROFILE_EKU}* profile OID, found {profile}")
    elif profile[0] in reh_profile:
        errors.append("signing-identity.json: the profile OID is the rehearsal's")
    if TEST_PROFILE_EKU in ekus:
        errors.append(f"signing-identity.json: {TEST_PROFILE_EKU} is the Test profile's EKU, not production's")
    if len(ekus) != len(set(ekus)) or len(ekus) != 3:
        errors.append(f"signing-identity.json: the closed EKU set has {len(ekus)} entries, expected 3")
    return [f"identity: the production pins of scripts/signing-identity.json are complete (CN {cn}, root {root[:12]}...)"], errors


def check_release(repo, ref, version):
    """([lines], [errors]) of the tag run's first checks: see the module docstring."""
    errors = []
    if not RELEASE_VERSION_RE.fullmatch(version):
        errors.append(f"the version {version!r} is not MAJOR.MINOR.PATCH or MAJOR.MINOR.PATCH-rc.N")
    ws = workspace_version(repo / "Cargo.toml")
    if ws != version:
        errors.append(f"the version {version!r} is not the workspace's {ws!r}")
    if ref != f"refs/tags/v{version}":
        errors.append(f"the ref {ref!r} is not refs/tags/v{version}")
    _, ident_errors = check_identity(repo)
    errors += ident_errors
    if "-" not in version and placeholder_key(repo):
        errors.append(f"{version} is a final version and the updater key is the placeholder: commit the real public key first")
    kind = "pre-release" if "-" in version else "final version"
    return [f"release: {ref} is {version}, a {kind}; the production identity is pinned"], errors


def top_level_blocks(lines):
    """{key: [(line number, text)]} of the column-0 keys and their indented lines."""
    blocks, key = {}, None
    for n, line in enumerate(lines, 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if not line[0].isspace():
            key = line.split(":", 1)[0].strip()
            blocks.setdefault(key, []).append((n, line))
        elif key is not None:
            blocks[key].append((n, line))
    return blocks


def strip_comment(line):
    return line.split(" #", 1)[0].rstrip() if not line.lstrip().startswith("#") else ""


def permissions_ok(block_lines, allowed=("contents: read",)):
    """block_lines: the `permissions:` line and its indented lines. True when the block is exactly `allowed` (a job's
    entry of PERMISSIONS; `contents: read` alone for every other job and the workflow)."""
    first = strip_comment(block_lines[0][1]).split(":", 1)[1].strip()
    body = [strip_comment(l).strip() for _, l in block_lines[1:]]
    body = [b for b in body if b]
    return first == "" and sorted(body) == sorted(allowed)


def job_names(lines):
    """[job name or None per line] for the keys at two spaces of indentation under `jobs:`."""
    out, in_jobs, job = [], False, None
    for line in lines:
        if line and not line[0].isspace() and not line.startswith("#"):
            in_jobs = line.split(":", 1)[0].strip() == "jobs"
            job = None
        elif in_jobs:
            m = re.match(r"^  ([A-Za-z0-9_-]+):\s*$", line)
            if m:
                job = m.group(1)
        out.append(job if in_jobs else None)
    return out


def check_workflow(path):
    errors = []
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    uses = 0
    jobs = job_names(lines)
    for n, line in enumerate(lines, 1):
        if re.match(r"^\s*(-\s+)?uses:", line):
            uses += 1
            m = USES_RE.match(line)
            if not m or not PINNED_RE.match(m.group("value")):
                errors.append(f"{path}:{n}: not pinned by a 40-hex commit SHA: {line.strip()}")
            elif not (m.group("comment") and TAG_RE.match(m.group("comment").strip())):
                errors.append(f"{path}:{n}: no tag in a trailing comment: {line.strip()}")
        in_signing = jobs[n - 1] == SIGNING_JOB
        in_attest = jobs[n - 1] == ATTEST_JOB
        for pattern, what in FORBIDDEN:
            if not pattern.search(line):
                continue
            if line.lstrip().startswith("#") and "${{" not in line:
                continue
            if in_signing and what.startswith("an `environment:`") and line.strip() == SIGNING_ENVIRONMENT:
                continue
            if in_signing and what.startswith("`secrets`") and not line.lstrip().startswith("#") and all(
                    x in SIGNING_SECRETS for x in re.findall(r"\bsecrets\b(?:\.([A-Za-z0-9_]+))?", line)):
                continue
            if (in_signing or in_attest) and what.startswith("`id-token`") and line.strip() == "id-token: write":
                continue
            errors.append(f"{path}:{n}: {what}: {line.strip()}")
    blocks = top_level_blocks(lines)
    if "permissions" not in blocks:
        errors.append(f"{path}: no top-level permissions")
    elif not permissions_ok(blocks["permissions"]):
        errors.append(f"{path}: the top-level permissions are not `contents: read` alone")
    # Any job's (or step's) own permissions block: the same rule.
    for n, line in enumerate(lines, 1):
        m = re.match(r"^(\s+)permissions:", line)
        if not m:
            continue
        indent = len(m.group(1))
        block = [(n, line)]
        for k in range(n, len(lines)):
            nxt = lines[k]
            if nxt.strip() and len(nxt) - len(nxt.lstrip()) <= indent:
                break
            block.append((k + 1, nxt))
        if not permissions_ok(block, PERMISSIONS.get(jobs[n - 1], ["contents: read"])):
            errors.append(f"{path}:{n}: a permissions block that is not {PERMISSIONS.get(jobs[n - 1], ['contents: read'])}")
    if uses == 0:
        errors.append(f"{path}: no `uses:` line (is this a workflow?)")
    if Path(path).name == "release.yml":
        errors += release_rules(path, lines, jobs)
    return [f"workflow: {path}: {uses} uses: lines pinned, permissions contents: read (the closed per-job table for sign, attest and draft), environment, secrets and id-token only in the signing job (id-token also in attest)"], errors


def steps_of(lines, jobs):
    """[(job, first line number, [(line number, text)])] per step: a step starts at a `      - ` line (six spaces)."""
    out = []
    for n, line in enumerate(lines, 1):
        if jobs[n - 1] is None:
            continue
        if re.match(r"^      - ", line):
            out.append((jobs[n - 1], n, [(n, line)]))
        elif out and out[-1][0] == jobs[n - 1] and (not line.strip() or line.startswith("        ") or line.lstrip().startswith("#")):
            out[-1][2].append((n, line))
    return out


def step_body(step):
    return [l.strip() for _, l in step[2] if l.strip() and not l.lstrip().startswith("#")]


def first_difference(body, want):
    return next((f"{x!r} against {y!r}" for x, y in zip(body, want) if x != y), f"{len(body)} lines against {len(want)}")


def on_rules(path, lines):
    """The trigger set is closed; the only tag filter is `tags: ["v*"]` under push."""
    errors = []
    blocks = top_level_blocks(lines)
    body = [(n, l) for n, l in blocks.get("on", [])[1:] if not l.lstrip().startswith("#")]
    keys = [l.strip().split(":", 1)[0] for _, l in body if len(l) - len(l.lstrip()) == 2]
    if sorted(keys) != ["pull_request", "push", "workflow_dispatch"]:
        errors.append(f"{path}: `on:` is {sorted(keys)}, expected pull_request, push and workflow_dispatch")
    tags = [(n, l.strip()) for n, l in body if l.strip().startswith("tags")]
    if [t for _, t in tags] != ['tags: ["v*"]']:
        errors.append(f"{path}: the tag filters are {[t for _, t in tags]}, expected exactly `tags: [\"v*\"]` once")
    else:
        push_at = next((n for n, l in body if l.strip() == "push:"), None)
        pull_at = next((n for n, l in body if l.strip() == "pull_request:"), None)
        if push_at is None or tags[0][0] < push_at or (pull_at is not None and push_at < pull_at < tags[0][0]):
            errors.append(f"{path}: `tags:` is not under `push:`")
    return errors


def release_rules(path, lines, jobs):
    """The mode, the signing job, the release path (E7-3 parts 2b-1 and 2b-2): see the module docstring."""
    errors = on_rules(path, lines)
    code = [(n, l) for n, l in enumerate(lines, 1) if not l.lstrip().startswith("#")]
    stripped = {n: l.strip() for n, l in code}
    names = set(j for j in jobs if j)
    for j in (SIGNING_JOB, MODE_JOB, ATTEST_JOB, DRAFT_JOB):
        if j not in names:
            errors.append(f"{path}: no `{j}` job")
    steps = steps_of(lines, jobs)
    # The mode output and its step, in the preflight job.
    pre = [stripped[n] for n, _ in code if jobs[n - 1] == MODE_JOB]
    mode_steps = [st for st in steps if st[0] == MODE_JOB and any(l.strip() == "id: mode" for _, l in st[2])]
    if len(mode_steps) != 1:
        errors.append(f"{path}: {len(mode_steps)} steps with `id: mode` in the {MODE_JOB} job, expected one")
    else:
        body = step_body(mode_steps[0])
        if body != MODE_STEP:
            errors.append(f"{path}:{mode_steps[0][1]}: the mode step is not the committed text (first difference: {first_difference(body, MODE_STEP)})")
    release_steps = [st for st in steps if st[0] == MODE_JOB and any(l.strip().startswith("- name: The release checks") for _, l in st[2])]
    if len(release_steps) != 1:
        errors.append(f"{path}: {len(release_steps)} release-check steps in the {MODE_JOB} job, expected one")
    elif step_body(release_steps[0]) != RELEASE_STEP:
        errors.append(f"{path}:{release_steps[0][1]}: the release-check step is not the committed text "
                      f"(first difference: {first_difference(step_body(release_steps[0]), RELEASE_STEP)})")
    mode_lines = {n for st in mode_steps for n, _ in st[2]}
    for n, l in code:
        if n not in mode_lines and (MODE_ASSIGN.search(l) or MODE_BUILTIN.search(l)):
            errors.append(f"{path}:{n}: an assignment to mode/MODE outside the mode step: {l.strip()}")
    if MODE_OUTPUT not in pre:
        errors.append(f"{path}: the {MODE_JOB} job lacks the output line `{MODE_OUTPUT}`")
    if not any(re.match(r"^(- )?id: mode$", x) for x in pre):
        errors.append(f"{path}: the {MODE_JOB} job has no step `id: mode`")
    # Each of the three release-path jobs: its `if:`, its permissions block, and (sign) its environment.
    for job, want in JOB_IF.items():
        own = [stripped[n] for n, _ in code if jobs[n - 1] == job]
        if job in names and want not in own:
            errors.append(f"{path}: the {job} job lacks the line `{want}`")
        job_ifs = [n for n, l in code if jobs[n - 1] == job and l.startswith("    if:")]
        if job in names and len(job_ifs) != 1:
            errors.append(f"{path}: the {job} job has {len(job_ifs)} job-level `if:` lines, expected one")
        if job in PERMISSIONS and job in names and "permissions:" not in own:
            errors.append(f"{path}: the {job} job has no `permissions:` block (its own: {PERMISSIONS[job]})")
    sign = [stripped[n] for n, _ in code if jobs[n - 1] == SIGNING_JOB]
    if SIGNING_JOB in names and SIGNING_ENVIRONMENT not in sign:
        errors.append(f"{path}: the {SIGNING_JOB} job lacks the line `{SIGNING_ENVIRONMENT}`")
    # The event is tested once, in the mode step; N1: no self-test mode or flag pins in a release workflow.
    for n, l in code:
        if "github.event_name" in l and jobs[n - 1] not in (MODE_JOB, None):
            errors.append(f"{path}:{n}: `github.event_name` outside the {MODE_JOB} job (the mode is keyed once): {l.strip()}")
        if "--allow-unpinned" in l:
            errors.append(f"{path}:{n}: `--allow-unpinned` in a release workflow: {l.strip()}")
        if N1_WORDS.search(l):
            errors.append(f"{path}:{n}: `{N1_WORDS.search(l).group(0)}` in a release workflow (the self-test mode and flag pins are the CI self-test's): {l.strip()}")
        job = jobs[n - 1]
        for m in re.finditer(r"\buses:\s*([^\s@]+)", l):
            action = m.group(1)
            if action.startswith("actions/attest") and job != ATTEST_JOB:
                errors.append(f"{path}:{n}: `{action}` outside the {ATTEST_JOB} job: {l.strip()}")
            if action.startswith("azure/login") and job != SIGNING_JOB:
                errors.append(f"{path}:{n}: `azure/login` outside the {SIGNING_JOB} job: {l.strip()}")
            if job == ATTEST_JOB and action not in ("actions/download-artifact", "actions/attest"):
                errors.append(f"{path}:{n}: the {ATTEST_JOB} job uses `{action}`, only download-artifact and attest are allowed")
        if re.search(r"\bgh\s+release\b", l):
            if job != DRAFT_JOB:
                errors.append(f"{path}:{n}: `gh release` outside the {DRAFT_JOB} job: {l.strip()}")
            elif not re.search(r"\bgh\s+release\s+(create|view)\b", l):
                errors.append(f"{path}:{n}: only `gh release create` and `gh release view` are allowed: {l.strip()}")
        if re.search(r"release\s+(edit|upload|delete)\b|--draft=(false|0)|gh\s+api\b[^\n]*(releases|-X|--method)", l):
            errors.append(f"{path}:{n}: a command that could edit or publish a release: {l.strip()}")
    for job, first, body in steps:
        joined = " ".join(l.strip() for _, l in body if not l.lstrip().startswith("#"))
        if job == DRAFT_JOB and re.search(r"\bgh\s+release\s+create\b", joined):
            for need in ("--draft", "--verify-tag", "--latest=false"):
                if not re.search(re.escape(need) + r"(?![\w=-])", joined):
                    errors.append(f"{path}:{first}: `gh release create` lacks {need}")
            if "--draft=" in joined:
                errors.append(f"{path}:{first}: `--draft=` with a value")
    # The draft job is committed text; the verification steps cannot be removed, skipped or made to pass.
    own = [(n, l.strip()) for n, l in code if jobs[n - 1] == DRAFT_JOB]
    want = [l.strip() for l in DRAFT_JOB_YAML.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    if DRAFT_JOB in names and [x for _, x in own] != want:
        errors.append(f"{path}:{own[0][0] if own else 0}: the draft job is not the committed text "
                      f"(first difference: {first_difference([x for _, x in own], want)})")
    for n, l in code:
        s = l.strip()
        if "continue-on-error" in s:
            errors.append(f"{path}:{n}: `continue-on-error` in a release workflow: {s}")
        if re.search(r"\bset\s+\+e\b", s):
            errors.append(f"{path}:{n}: `set +e` in a release workflow: {s}")
        if FALSE_IF_RE.match(s):
            errors.append(f"{path}:{n}: an `if:` that is always false: {s}")
        if s.startswith("retention-days:") and not RETENTION_RE.match(s):
            errors.append(f"{path}:{n}: a retention that is not `retention-days: ${{{{ needs.preflight.outputs.mode == 'release' && 1 || <days> }}}}`: {s}")
        if re.match(r"^SIGN:", s) and s != SIGN_LINE:
            errors.append(f"{path}:{n}: a SIGN line that is not `{SIGN_LINE}`: {s}")
    for j in SIGN_JOBS:
        if j in names and not any(jobs[n - 1] == j and l.strip() == SIGN_LINE for n, l in code):
            errors.append(f"{path}: the {j} job lacks the line `{SIGN_LINE}`")
    if "assemble" in names and not any(jobs[n - 1] == "assemble" and l.strip() == SIGN_LINE for n, l in code):
        errors.append(f"{path}: the assemble job lacks the line `{SIGN_LINE}`")
    verify = [st for st in steps if st[0] == "assemble" and any("every signature verified" in l for _, l in st[2][:1])]
    vwant = [l.strip() for l in VERIFY_STEP_YAML.splitlines() if l.strip() and not l.lstrip().startswith("#")]
    if "assemble" in names and len(verify) != 1:
        errors.append(f"{path}: {len(verify)} signature-verification steps in assemble, expected one")
    elif verify and step_body(verify[0]) != vwant:
        errors.append(f"{path}:{verify[0][1]}: assemble's verification step is not the committed text "
                      f"(first difference: {first_difference(step_body(verify[0]), vwant)})")
    leafs = [st for st in steps if re.search(r"e7-verify-signatures\.py\s+leaf\b", " ".join(step_body(st)))]
    sign_leafs = [st for st in leafs if st[0] == SIGNING_JOB]
    if SIGNING_JOB in names:
        if len(sign_leafs) != 1:
            errors.append(f"{path}: {len(sign_leafs)} `leaf` calls in the {SIGNING_JOB} job, expected one")
        else:
            first_bundle = next((n for n, l in code if jobs[n - 1] == SIGNING_JOB and "cargo-tauri" in l), None)
            if first_bundle is not None and sign_leafs[0][1] > first_bundle:
                errors.append(f"{path}:{sign_leafs[0][1]}: the `leaf` call is after the first cargo-tauri line ({first_bundle})")
            if first_bundle is None:
                errors.append(f"{path}: the {SIGNING_JOB} job has no cargo-tauri line to order the `leaf` call against")
            lb = step_body(sign_leafs[0])
            if "set -euo pipefail" not in lb or any(x.startswith("if:") for x in lb):
                errors.append(f"{path}:{sign_leafs[0][1]}: the leaf step lacks `set -euo pipefail` or has an `if:`")
    for job, first, body in steps:
        text = step_body((job, first, body))
        if any("e7-verify-signatures.py" in x for x in text):
            for x in text:
                if UNCHECKED_RE.search(x):
                    errors.append(f"{path}:{first}: a verifier step swallows a failure: {x}")
    # Steps: the test root and both identity files belong to their modes.
    for job, first, body in steps:
        text = [(n, l.strip()) for n, l in body if not l.lstrip().startswith("#")]
        flat = [t for _, t in text]
        word = next((TEST_ROOT_WORDS.search(t).group(0) for t in flat if TEST_ROOT_WORDS.search(t)), None)
        if word and REHEARSAL_IF not in flat:
            errors.append(f"{path}:{first}: a step that uses `{word}` (the test root) lacks `{REHEARSAL_IF}`")
        for n, t in text:
            for fname, pattern in IDENTITY_LINES.items():
                if re.search(r"(?<![\w-])" + re.escape(fname), t):
                    if not pattern.match(t):
                        errors.append(f"{path}:{n}: {fname} outside its `<mode>) identity=... ;;` line: {t}")
                    if 'case "$MODE" in' not in flat or MODE_ENV not in flat:
                        errors.append(f"{path}:{n}: {fname} is chosen in a step without `case \"$MODE\" in` and `{MODE_ENV}`")
        joined = " ".join(flat)
        # Every verifier call but reconcile, --self-test and uninstaller-check passes --mode "$MODE" (leaf included).
        for seg in joined.split("e7-verify-signatures.py")[1:]:
            words = seg.split()
            if not words or words[0] in ("reconcile", "--self-test", "uninstaller-check", "fake-nsis"):
                continue
            if '--mode "$MODE"' not in seg:
                errors.append(f"{path}:{first}: a verifier call ({' '.join(words[:3])} ...) lacks `--mode \"$MODE\"`")
    return errors


def run(lines_errors):
    lines, errors = lines_errors
    for e in errors:
        print(f"e7-preflight: {e}", file=sys.stderr)
    if errors:
        return 1
    for l in lines:
        print(l)
    return 0


def main(argv):
    if argv == ["--self-test"]:
        return self_test()
    if argv and argv[0] == "version" and len(argv) in (1, 3) and (len(argv) == 1 or argv[1] == "--repo"):
        repo = Path(argv[2]) if len(argv) == 3 else Path(__file__).resolve().parent.parent
        return run(check_version(repo))
    if len(argv) == 2 and argv[0] == "workflow":
        return run(check_workflow(argv[1]))
    root = Path(__file__).resolve().parent.parent
    if argv and argv[0] == "identity" and argv[1:] in ([], ["--repo"] + argv[2:3]) and len(argv) in (1, 3):
        return run(check_identity(Path(argv[2]) if len(argv) == 3 else root))
    if argv and argv[0] == "release" and len(argv) in (5, 7) and argv[1] == "--ref" and argv[3] == "--version" \
            and (len(argv) == 5 or argv[5] == "--repo"):
        return run(check_release(Path(argv[6]) if len(argv) == 7 else root, argv[2], argv[4]))
    print(__doc__, file=sys.stderr)
    return 2


GOOD = """\
name: Release
on:
  workflow_dispatch:
permissions:
  contents: read
jobs:
  a:
    runs-on: ubuntu-24.04
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@0123456789abcdef0123456789abcdef01234567 # v6.0.1
      - name: x
        uses: actions/upload-artifact@0123456789abcdef0123456789abcdef01234567  # v7.0.0
        with:
          name: environments
      - run: echo "${{ github.sha }}"
"""

SHA40 = "0123456789abcdef0123456789abcdef01234567"
RELEASE = """\
name: Release
on:
  pull_request:
    paths:
      - scripts/e7-*
  push:
    branches: [main]
    paths:
      - scripts/e7-*
    tags: ["v*"]
  workflow_dispatch:
permissions:
  contents: read
jobs:
  preflight:
    runs-on: ubuntu-24.04
    outputs:
      mode: ${{ steps.mode.outputs.mode }}
    steps:
      - uses: actions/checkout@@@SHA@ # v6.0.1
@@MODE@@
@@RELEASE@@
  sign:
    runs-on: ubuntu-24.04
    needs: [preflight]
    @@SIGN_IF@@
    @@SIGN_ENV@@
    permissions:
      contents: read
      id-token: write
    steps:
      - run: echo ok
        env:
          X: ${{ secrets.AZURE_CLIENT_ID }}
      - name: leaf
        env:
          MODE: ${{ needs.preflight.outputs.mode }}
        run: |
          set -euo pipefail
          python -I scripts/e7-verify-signatures.py leaf x.exe --identity "$identity" --mode "$MODE"
      - run: x/cargo-tauri.exe bundle
  assemble:
    runs-on: ubuntu-24.04
    needs: [preflight, sign]
    env:
      @@SIGN@@
    steps:
      - name: Test root
        if: needs.preflight.outputs.mode == 'rehearsal'
        run: python -I scripts/e7-test-root.py x
      - name: Verify
        env:
          MODE: ${{ needs.preflight.outputs.mode }}
        run: |
          case "$MODE" in
            rehearsal) identity=scripts/signing-identity-rehearsal.json ;;
            release) identity=scripts/signing-identity.json ;;
          esac
          python -I scripts/e7-verify-signatures.py leaf x.exe --identity "$identity" --mode "$MODE"
          python -I scripts/e7-verify-signatures.py reconcile --signed s --ledger l --inputs i
          python -I scripts/e7-verify-signatures.py d --identity "$identity" --mode "$MODE"
          echo verified
@@VERIFY@@
  attest:
    runs-on: ubuntu-24.04
    needs: [preflight, assemble]
    @@ATTEST_IF@@
    permissions:
      contents: read
      id-token: write
      attestations: write
    steps:
      - uses: actions/download-artifact@@@SHA@ # v7.0.0
      - uses: actions/attest@@@SHA@ # v4.2.2
        with:
          subject-checksums: x
@@DRAFT@@
"""


def release_fixture():
    return (RELEASE.replace("@@MODE@@", MODE_STEP_YAML.rstrip("\n")).replace("@@RELEASE@@", RELEASE_STEP_YAML.rstrip("\n"))
            .replace("@@SIGN_IF@@", SIGNING_IF).replace("@@SIGN_ENV@@", SIGNING_ENVIRONMENT)
            .replace("@@ATTEST_IF@@", JOB_IF[ATTEST_JOB]).replace("@@SIGN@@", SIGN_LINE).replace("@@VERIFY@@", VERIFY_STEP_YAML.rstrip("\n"))
            .replace("@@DRAFT@@", DRAFT_JOB_YAML.rstrip("\n")).replace("@@SHA@", SHA40))


RELEASE = release_fixture()


def self_test():
    failures = []

    def check(name, ok):
        print(f"{'ok' if ok else 'FAIL'}: {name}")
        if not ok:
            failures.append(name)

    with tempfile.TemporaryDirectory() as t:
        t = Path(t)

        def wf(text, name):
            p = t / f"{name}.yml"
            p.write_text(text, encoding="utf-8")
            return check_workflow(p)[1]

        check("a pinned workflow passes", wf(GOOD, "good") == [])
        sha = "0123456789abcdef0123456789abcdef01234567"
        cases = [
            ("a tag instead of a SHA", GOOD.replace(f"checkout@{sha} # v6.0.1", "checkout@v6"), "not pinned"),
            ("a short SHA", GOOD.replace(f"checkout@{sha}", "checkout@0123456"), "not pinned"),
            ("a SHA without its tag", GOOD.replace(f"checkout@{sha} # v6.0.1", f"checkout@{sha}"), "no tag"),
            ("a local action", GOOD.replace(f"actions/checkout@{sha}", "./local"), "not pinned"),
            ("write permissions", GOOD.replace("permissions:\n  contents: read", "permissions:\n  contents: write"), "top-level"),
            ("extra top-level permissions", GOOD.replace("permissions:\n  contents: read", "permissions:\n  contents: read\n  packages: read"), "top-level"),
            ("read-all", GOOD.replace("permissions:\n  contents: read", "permissions: read-all"), "top-level"),
            ("no top-level permissions", GOOD.replace("permissions:\n  contents: read\njobs", "jobs"), "no top-level"),
            ("a job's write permissions", GOOD.replace("    permissions:\n      contents: read", "    permissions:\n      contents: write"), "permissions block"),
            ("an environment", GOOD.replace("    runs-on: ubuntu-24.04", "    runs-on: ubuntu-24.04\n    environment: release"), "environment"),
            ("a secret", GOOD.replace("github.sha", "secrets.TOKEN"), "secrets."),
            ("OIDC", GOOD.replace("    permissions:\n      contents: read", "    permissions:\n      contents: read\n      id-token: write"), "id-token"),
        ]
        sign_job = (
            f"  sign:\n    runs-on: ubuntu-24.04\n    {SIGNING_ENVIRONMENT}\n"
            "    permissions:\n      contents: read\n      id-token: write\n    steps:\n      - run: echo ok\n"
            "        env:\n          X: ${{ secrets.AZURE_CLIENT_ID }}\n")
        check("the signing job as part 2b-2 allows it passes", wf(GOOD + sign_job, "signing") == [])
        for name, text, expect in [
            ("another environment in the signing job", (GOOD + sign_job).replace("'rehearsal'", "'staging'"), "environment"),
            ("another secret in the signing job", (GOOD + sign_job).replace("AZURE_CLIENT_ID", "OTHER"), "secrets."),
            ("id-token in another job", GOOD + sign_job.replace("sign:", "other:"), "id-token"),
            ("the environment expression on the event", (GOOD + sign_job).replace("needs.preflight.outputs.mode", "github.event_name"), "environment"),
            ("a signing job without id-token write", (GOOD + sign_job).replace("      id-token: write\n", ""), "permissions block"),
            ("an extra permission in the signing job", (GOOD + sign_job).replace("id-token: write", "id-token: write\n      packages: write"), "permissions block"),
        ]:
            errs = wf(text, name.replace(" ", "-"))
            check(f"{name} fails ({errs[0] if errs else 'no error'})", any(expect in e for e in errs))
        for name, text, expect in cases:
            errs = wf(text, name.replace(" ", "-").replace("'", ""))
            check(f"{name} fails ({errs[0] if errs else 'no error'})", any(expect in e for e in errs))


        # E7-3 part 2b-1: the mode keyed once, the signing job, the test root and the rehearsal identity.
        rel_dir = t / "release"
        rel_dir.mkdir()

        def rel(text):
            q = rel_dir / "release.yml"
            q.write_text(text, encoding="utf-8")
            return check_workflow(q)[1]

        check("a release workflow with the mode keyed once passes", rel(RELEASE) == [])
        for name, text, expect in [
            ("a changed mode output", RELEASE.replace("mode: ${{ steps.mode.outputs.mode }}", "mode: rehearsal"), "output line"),
            ("a preflight without the mode step", RELEASE.replace("id: mode", "id: other"), "no step `id: mode`"),
            ("the sign job without its if", RELEASE.replace(f"    {SIGNING_IF}\n", ""), "lacks the line `if:"),
            ("the sign job's if on the event", RELEASE.replace(f"    {SIGNING_IF}", "    if: ${{ github.event_name == 'workflow_dispatch' }}"), "lacks the line `if:"),
            ("the sign job's if for the rehearsal alone", RELEASE.replace(f"    {SIGNING_IF}", "    if: ${{ needs.preflight.outputs.mode == 'rehearsal' }}"), "lacks the line `if:"),
            ("the sign job's environment on the event",
             RELEASE.replace(SIGNING_ENVIRONMENT, "environment: ${{ github.event_name == 'workflow_dispatch' && 'rehearsal' || '' }}"), "environment"),
            ("the sign job's environment with a fallback", RELEASE.replace("&& 'rehearsal' || ''", "&& 'rehearsal' || 'release'"), "environment"),
            ("the sign job's release environment not keyed on the mode", RELEASE.replace("mode == 'release' && 'release'", "mode != 'x' && 'release'"), "environment"),
            ("the event tested in another job", RELEASE.replace("echo verified", "echo ${{ github.event_name }}"), "keyed once"),
            ("the test root without the rehearsal condition", RELEASE.replace("        if: needs.preflight.outputs.mode == 'rehearsal'\n", ""), "e7-test-root.py` (the test root) lacks"),
            ("the test root under SIGN", RELEASE.replace("if: needs.preflight.outputs.mode == 'rehearsal'", "if: env.SIGN == '1'"), "e7-test-root.py` (the test root) lacks"),
            ("the rehearsal identity chosen without the mode",
             RELEASE.replace("rehearsal) identity=scripts/signing-identity-rehearsal.json ;;", "identity=scripts/signing-identity-rehearsal.json"), "outside its"),
            ("the identity case without MODE", RELEASE.replace('case "$MODE" in', 'case "$X" in'), "chosen in a step without"),
            ("the verifier without --mode", RELEASE.replace(' --mode "$MODE"', ""), "lacks `--mode"),
            ("--allow-unpinned", RELEASE.replace("--identity", "--allow-unpinned --identity"), "--allow-unpinned"),
            ("id-token in another job", RELEASE.replace("  assemble:\n    runs-on: ubuntu-24.04\n", "  assemble:\n    runs-on: ubuntu-24.04\n    permissions:\n      contents: read\n      id-token: write\n"), "permissions block"),
            ("an environment in another job", RELEASE.replace("  assemble:\n    runs-on: ubuntu-24.04\n", "  assemble:\n    runs-on: ubuntu-24.04\n    environment: rehearsal\n"), "environment"),
            ("a secret in another job", RELEASE.replace("echo verified", "echo ${{ secrets.AZURE_CLIENT_ID }}"), "secrets."),
            ("no sign job", RELEASE.replace("  sign:", "  signx:"), "no `sign` job"),
        ]:
            errs = rel(text)
            check(f"{name} fails ({errs[0] if errs else 'no error'})", any(expect in e for e in errs))

        mode_run = "        run: |\n          set -euo pipefail\n"
        for name, text, expect in [
            ("the other-tag refusal deleted from the mode step",
             RELEASE.replace('            refs/tags/*) echo "no mode for the tag $REF"; exit 1 ;;\n', ""), "not the committed text"),
            ("a tag run with any event becoming a release",
             RELEASE.replace('if [ "$EVENT" = push ]; then mode=release; else echo "a v* tag with the event $EVENT"; exit 1; fi', "mode=release"), "not the committed text"),
            ("the tag filter widened", RELEASE.replace('tags: ["v*"]', 'tags: ["*"]'), "tag filters"),
            ("a second tag filter", RELEASE.replace('  workflow_dispatch:\npermissions', '  workflow_dispatch:\n    tags: ["v*"]\npermissions'), "tag filters"),
            ("no tag filter", RELEASE.replace('    tags: ["v*"]\n', ""), "tag filters"),
            ("a schedule trigger", RELEASE.replace("  workflow_dispatch:\npermissions", "  workflow_dispatch:\n  schedule:\n    - cron: '0 0 * * *'\npermissions"), "`on:` is"),
            ("a release-created trigger", RELEASE.replace("  workflow_dispatch:\npermissions", "  workflow_dispatch:\n  release:\n    types: [created]\npermissions"), "`on:` is"),
            ("a push resolving to rehearsal", RELEASE.replace("push|pull_request) mode=unsigned", "push|pull_request) mode=rehearsal"), "not the committed text"),
            ("MODE set before the case in the mode step", RELEASE.replace(mode_run, mode_run + "          mode=rehearsal\n"), "not the committed text"),
            ("MODE set in another step", RELEASE.replace("echo verified", "MODE=rehearsal"), "assignment to mode/MODE"),
            ("Import-Certificate in its own step under SIGN",
             RELEASE.replace("      - name: Verify\n", "      - name: Import\n        if: env.SIGN == '1'\n        run: pwsh -Command Import-Certificate -FilePath x.cer\n      - name: Verify\n"),
             "Import-Certificate"),
            ("the root store path in a step without the rehearsal condition",
             RELEASE.replace("      - name: Verify\n", "      - name: Root\n        run: echo Cert:\\LocalMachine\\Root\n      - name: Verify\n"), "LocalMachine"),
            ("test-root.cer in a step without the rehearsal condition",
             RELEASE.replace("      - name: Verify\n", "      - name: Cer\n        run: cat test-root.cer\n      - name: Verify\n"), "test-root.cer"),
            ("secrets with an index", RELEASE.replace("echo verified", "echo ${{ secrets['AZURE_CLIENT_ID'] }}"), "secrets"),
            ("toJSON(secrets)", RELEASE.replace("echo verified", "echo ${{ toJSON(secrets) }}"), "secrets"),
            ("a secret in a commented line of a run block", RELEASE.replace("echo verified", "# ${{ secrets.AZURE_CLIENT_ID }}"), "secrets"),
            ("toJSON(secrets) in the sign job", RELEASE.replace("X: ${{ secrets.AZURE_CLIENT_ID }}", "X: ${{ toJSON(secrets) }}"), "secrets"),
        ]:
            errs = rel(text)
            check(f"{name} fails ({errs[0] if errs else 'no error'})", any(expect in e for e in errs))
        check("a commented secret without an expression passes", rel(RELEASE.replace("echo verified", "# secrets.X is a comment\n          echo verified")) == [])

        # E7-3 part 2b-2: the release path (attest, draft, N1, N4, the closed permission table).
        for name, text, expect in [
            ("no attest job", RELEASE.replace("  attest:", "  attestx:"), "no `attest` job"),
            ("no draft job", RELEASE.replace("  draft:", "  draftx:"), "no `draft` job"),
            ("the attest job on any mode", RELEASE.replace(JOB_IF[ATTEST_JOB], "if: ${{ !cancelled() }}"), f"attest job lacks the line"),
            ("the attest job without a gate job", RELEASE.replace(" && needs.smoke-x64.result == 'success'", "", 1), "lacks the line"),
            ("the draft job without the attest gate", RELEASE.replace(JOB_IF[DRAFT_JOB], gate_if()), "draft job lacks the line"),
            ("a second job-level if in draft", RELEASE.replace("    permissions:\n      contents: write", "    if: ${{ true }}\n    permissions:\n      contents: write"), "job-level `if:`"),
            ("the attest job without id-token", RELEASE.replace("      id-token: write\n      attestations: write", "      attestations: write"), "permissions block"),
            ("the attest job without attestations", RELEASE.replace("      id-token: write\n      attestations: write", "      id-token: write"), "permissions block"),
            ("the attest job with contents write", RELEASE.replace("      contents: read\n      id-token: write\n      attestations: write", "      contents: write\n      id-token: write\n      attestations: write"), "permissions block"),
            ("the attest job with packages write", RELEASE.replace("attestations: write", "attestations: write\n      packages: write"), "permissions block"),
            ("the draft job with id-token", RELEASE.replace("      contents: write\n", "      contents: write\n      id-token: write\n"), "permissions block"),
            ("the draft job with contents read", RELEASE.replace("      contents: write\n", "      contents: read\n"), "permissions block"),
            ("the draft job without permissions", RELEASE.replace("    permissions:\n      contents: write\n", ""), "no `permissions:` block"),
            ("contents write in another job", RELEASE.replace("  assemble:\n    runs-on: ubuntu-24.04\n", "  assemble:\n    runs-on: ubuntu-24.04\n    permissions:\n      contents: write\n"), "permissions block"),
            ("attestations write in another job", RELEASE.replace("  assemble:\n    runs-on: ubuntu-24.04\n", "  assemble:\n    runs-on: ubuntu-24.04\n    permissions:\n      contents: read\n      attestations: write\n"), "permissions block"),
            ("the attest action in another job", RELEASE.replace("      - name: Verify\n", f"      - uses: actions/attest@{SHA40} # v4.2.2\n      - name: Verify\n"), "outside the attest job"),
            ("the attest action in the sign job", RELEASE.replace("      - run: echo ok\n", f"      - uses: actions/attest@{SHA40} # v4.2.2\n      - run: echo ok\n"), "outside the attest job"),
            ("a checkout in the attest job", RELEASE.replace(f"      - uses: actions/attest@{SHA40} # v4.2.2", f"      - uses: actions/checkout@{SHA40} # v6.0.1"), "only download-artifact and attest"),
            ("azure/login outside sign", RELEASE.replace("      - name: Verify\n", f"      - uses: azure/login@{SHA40} # v3.1.0\n      - name: Verify\n"), "azure/login` outside"),
            ("gh release in another job", RELEASE.replace("echo verified", "gh release create v1"), "outside the draft job"),
            ("gh release edit in the draft job", RELEASE.replace("gh release view", "gh release edit"), "only `gh release create` and"),
            ("gh release upload in the draft job", RELEASE.replace("gh release view", "gh release upload"), "only `gh release create` and"),
            ("gh release create without --draft", RELEASE.replace("--draft --verify-tag", "--verify-tag"), "lacks --draft"),
            ("gh release create without --verify-tag", RELEASE.replace("--verify-tag ", ""), "lacks --verify-tag"),
            ("gh release create without --latest=false", RELEASE.replace(" --latest=false", ""), "lacks --latest=false"),
            ("--draft=false", RELEASE.replace("--draft --verify-tag", "--draft=false --verify-tag"), "could edit or publish"),
            ("a release edit command anywhere", RELEASE.replace("echo verified", "gh release edit v1 --draft=false"), "outside the draft job"),
            ("a release publish through the API", RELEASE.replace("echo verified", "gh api -X PATCH repos/x/y/releases/1"), "could edit or publish"),
            ("the release-check step altered", RELEASE.replace("python -I scripts/e7-preflight.py release", "python -I scripts/e7-preflight.py version"), "release-check step is not the committed text"),
            ("the release-check step removed", RELEASE.replace("The release checks (a v* tag only)", "Something else"), "release-check steps"),
            ("the release-check step without its if", RELEASE.replace("        if: steps.mode.outputs.mode == 'release'\n", ""), "not the committed text"),
            ("selftest in the workflow", RELEASE.replace("echo verified", "--mode selftest"), "selftest"),
            ("--subject in the workflow", RELEASE.replace("echo verified", "echo --subject x"), "--subject"),
            ("--issuer in the workflow", RELEASE.replace("echo verified", "echo --issuer x"), "--issuer"),
            ("--eku in the workflow", RELEASE.replace("echo verified", "echo --eku x"), "--eku"),
            ("the leaf check without --mode", RELEASE.replace('leaf x.exe --identity "$identity" --mode "$MODE"', 'leaf x.exe --identity "$identity"'), "lacks `--mode"),
            ("the production identity outside its line", RELEASE.replace("release) identity=scripts/signing-identity.json ;;", "identity=scripts/signing-identity.json"), "outside its"),
            ("the production identity in a step without the mode", RELEASE.replace("echo verified", "cat scripts/signing-identity.json"), "outside its"),
        ] + [
            (f"N4: {what}", RELEASE.replace("echo verified", cmd), "assignment to mode/MODE") for what, cmd in [
                ("export", "export MODE=release"), ("export without a value", "export mode"), ("read", "read -r mode <<< release"),
                ("declare", "declare -x mode=release"), ("local", "local MODE=release"), ("printf -v", "printf -v mode %s release"),
                ("+=", "mode+=release"), ("GITHUB_OUTPUT", 'echo "mode=release" >> "$GITHUB_OUTPUT"'),
                ("GITHUB_ENV", 'echo "MODE=release" >> "$GITHUB_ENV"'), ("a group", '{ echo MODE=release; } >> "$GITHUB_ENV"'),
                ("a subshell", "(mode=release)"), ("a one-line if", "if true; then MODE=release; fi")]
        ]:
            errs = rel(text)
            check(f"{name} fails ({errs[0] if errs else 'no error'})", any(expect in e for e in errs))
        # Fix round 1 (R-review of PR 189): the draft job is committed text; the verification steps cannot be disarmed.
        D = DRAFT_JOB_YAML.rstrip("\n")
        flags_line = "          flags=(--draft --verify-tag --latest=false)\n"
        for name, text, expect in [
            ("flags reassigned before gh release create", RELEASE.replace(flags_line, flags_line + "          flags=(--latest)\n"), "draft job is not the committed text"),
            ("--draft left only in an echo", RELEASE.replace(flags_line, '          echo "--draft"\n          flags=(--verify-tag --latest=false)\n'), "draft job is not the committed text"),
            ("a third-party action in draft", RELEASE.replace("      - name: The assets against assemble", f"      - uses: softprops/action-gh-release@{SHA40} # v2.0.0\n      - name: The assets against assemble", 1), "draft job is not the committed text"),
            ("curl -X PATCH in draft", RELEASE.replace(flags_line, flags_line + "          curl -X PATCH -H \"Authorization: Bearer $GH_TOKEN\" x\n"), "draft job is not the committed text"),
            ("gh api -F draft=false in draft", RELEASE.replace(flags_line, flags_line + "          gh api repos/x/y/releases/1 -F draft=false\n"), "draft job is not the committed text"),
            ("git push with the token in draft", RELEASE.replace(flags_line, flags_line + "          git push https://x:$GH_TOKEN@github.com/x/y HEAD:main\n"), "draft job is not the committed text"),
            ("persist-credentials removed from draft", RELEASE.replace("          persist-credentials: false\n", "", 1) if D.count("persist-credentials") else RELEASE, "draft job is not the committed text"),
            ("the SUMS check removed from draft", RELEASE.replace('          test "$(sha256sum "$A/SHA256SUMS" | cut -d \' \' -f 1)" = "$SUMS" || { echo "SHA256SUMS is not assemble\'s"; exit 1; }\n', ""), "draft job is not the committed text"),
            ("GH_TOKEN job-wide in draft", RELEASE.replace("      VERSION: ${{ needs.preflight.outputs.version }}\n      SUMS:", "      GH_TOKEN: ${{ github.token }}\n      VERSION: ${{ needs.preflight.outputs.version }}\n      SUMS:"), "draft job is not the committed text"),
            ("the leaf step deleted", RELEASE.replace("      - name: leaf\n", "      - name: other\n").replace('leaf x.exe --identity "$identity" --mode "$MODE"', "echo skipped"), "0 `leaf` calls"),
            ("the leaf step with || true", RELEASE.replace('leaf x.exe --identity "$identity" --mode "$MODE"', 'leaf x.exe --identity "$identity" --mode "$MODE" || true'), "swallows a failure"),
            ("the leaf step with continue-on-error", RELEASE.replace("      - name: leaf\n", "      - name: leaf\n        continue-on-error: true\n"), "continue-on-error"),
            ("the leaf step with an if", RELEASE.replace("      - name: leaf\n", "      - name: leaf\n        if: false\n"), "always false"),
            ("the leaf step after the bundle", RELEASE.replace("      - run: x/cargo-tauri.exe bundle\n", "").replace("      - name: leaf\n", "      - run: x/cargo-tauri.exe bundle\n      - name: leaf\n"), "after the first cargo-tauri"),
            ("two leaf calls", RELEASE.replace("      - run: x/cargo-tauri.exe bundle\n", '      - run: python -I scripts/e7-verify-signatures.py leaf y.exe --identity i --mode "$MODE"\n      - run: x/cargo-tauri.exe bundle\n'), "2 `leaf` calls"),
            ("the leaf step without pipefail", RELEASE.replace("          set -euo pipefail\n          python -I scripts/e7-verify-signatures.py leaf", "          python -I scripts/e7-verify-signatures.py leaf"), "lacks `set -euo pipefail`"),
            ("if: false on assemble's verification", RELEASE.replace("      - name: Signatures reconciled with the ledgers, and every signature verified\n        if: env.SIGN == '1'", "      - name: Signatures reconciled with the ledgers, and every signature verified\n        if: false"), "always false"),
            ("an `|| true` after the full verifier call", RELEASE.replace("--version \"$VERSION\" --signtool", "--version \"$VERSION\" || true --signtool"), "swallows a failure"),
            ("SIGN 0 in assemble", RELEASE.replace(f"      {SIGN_LINE}", "      SIGN: '0'"), "SIGN line"),
            ("the SIGN line missing from assemble", RELEASE.replace(f"    env:\n      {SIGN_LINE}\n", ""), "assemble job lacks the line"),
            ("the verification step edited", RELEASE.replace("--signtool", "--signtool-x", 1), "verification step is not the committed text"),
            ("the verification step removed", RELEASE.replace("every signature verified", "something", 1), "0 signature-verification steps"),
            ("continue-on-error on an attest step", RELEASE.replace("      - uses: actions/attest@" + SHA40 + " # v4.2.2\n", "      - uses: actions/attest@" + SHA40 + " # v4.2.2\n        continue-on-error: true\n"), "continue-on-error"),
            ("continue-on-error on the preflight job", RELEASE.replace("  preflight:\n", "  preflight:\n    continue-on-error: true\n"), "continue-on-error"),
            ("set +e", RELEASE.replace("echo verified", "set +e"), "set +e"),
            ("a retention not keyed on the mode", RELEASE.replace("  assemble:\n", "  assemble:\n    x: [retention-days: 3]\n").replace("    x: [retention-days: 3]\n", "    retention-days: 7\n"), "a retention that is not"),
            ("a release retention of 14", RELEASE.replace("  assemble:\n", "  assemble:\n    retention-days: ${{ needs.preflight.outputs.mode == 'release' && 14 || 7 }}\n"), "a retention that is not"),
            ("N4: for MODE in", RELEASE.replace("echo verified", "for MODE in release; do echo $MODE; done"), "assignment to mode/MODE"),
            ("N4: ${MODE:=", RELEASE.replace("echo verified", "echo ${MODE:=release}"), "assignment to mode/MODE"),
            ("N4: eval", RELEASE.replace("echo verified", 'eval "x=1"'), "assignment to mode/MODE"),
        ]:
            errs = rel(text)
            check(f"{name} fails ({errs[0] if errs else 'no error'})", any(expect in e for e in errs))
        check("a retention keyed on the mode passes",
              rel(RELEASE.replace("  assemble:\n", "  assemble:\n    retention-days: ${{ needs.preflight.outputs.mode == 'release' && 1 || 7 }}\n")) == [])
        check("a reconcile call without --mode passes", rel(RELEASE) == [])
        check("the committed mode step and tag step are the ones the repository's release.yml has",
              all(step in (Path(__file__).resolve().parent.parent / ".github/workflows/release.yml").read_text(encoding="utf-8")
                  for step in (MODE_STEP_YAML, RELEASE_STEP_YAML)))
        rel_real = check_workflow(Path(__file__).resolve().parent.parent / ".github/workflows/release.yml")[1]
        check(f"the repository's release.yml passes every rule ({rel_real[0] if rel_real else 'no error'})", rel_real == [])

        def repo(version="0.0.1", workers="0.0.1", tauri="0.0.1", shell="0.0.1", key="PLACE"):
            r = t / f"repo-{len(list(t.iterdir()))}"
            (r / "workers").mkdir(parents=True)
            (r / "crates/lpk-gui/src").mkdir(parents=True)
            (r / "Cargo.toml").write_text(f'[workspace.package]\nversion = "{version}"\n', encoding="utf-8")
            (r / "workers/Cargo.toml").write_text(f'[workspace.package]\nversion = "{workers}"\n', encoding="utf-8")
            (r / "crates/lpk-gui/tauri.conf.json").write_text(
                json.dumps({"version": tauri, "plugins": {"updater": {"pubkey": key}}}), encoding="utf-8")
            (r / "crates/lpk-gui/tauri.nsis.conf.json").write_text(
                json.dumps({"bundle": {"resources": {"a": "bin/lpk.exe", "b": f"shell/{shell}/lpk_shell.dll"}}}),
                encoding="utf-8")
            (r / "crates/lpk-gui/src/update.rs").write_text('pub const PLACEHOLDER_KEY: &str = "PLACE";\n', encoding="utf-8")
            return r

        lines, errs = check_version(repo())
        check("agreeing versions pass", errs == [] and lines[0] == "version: 0.0.1")
        check("the placeholder key is not releasable",
              lines[1] == "releasable: no (unsigned; the updater key is a placeholder)")
        lines, errs = check_version(repo(key="RWS..."))
        check("a real key is still unsigned", errs == [] and lines[1] == "releasable: no (unsigned)")
        for name, kw, expect in [
            ("the workers' version", {"workers": "0.0.2"}, "workers/Cargo.toml"),
            ("tauri.conf.json's version", {"tauri": "0.0.2"}, "tauri.conf.json's version"),
            ("the overlay's shell folder", {"shell": "0.0.2"}, "shell destinations"),
        ]:
            errs = check_version(repo(**kw))[1]
            check(f"{name} disagreeing fails ({errs[0] if errs else 'no error'})", any(expect in e for e in errs))
        real = Path(__file__).resolve().parent.parent
        lines, errs = check_version(real)
        check(f"the repository's versions agree ({lines[0]})", errs == [])
        # The committed mode step, run under bash over (event, ref): a tag push is the release, a tag with any other event
        # is an error, a branch can never be the release and a tag can never be the rehearsal. The script is fed on stdin
        # with the two variables assigned first (an env block would not cross into a WSL bash); its $GITHUB_OUTPUT line
        # goes to stdout.
        bash = shutil.which("bash")
        probe = subprocess.run([bash, "-c", "echo up"], capture_output=True, text=True) if bash else None
        if probe is None or probe.stdout.strip() != "up":
            print("skip: no working bash for the mode table")
        else:
            body = MODE_STEP_YAML.split("run: |\n", 1)[1]
            script = "\n".join(l[10:] for l in body.splitlines()).replace(' >> "$GITHUB_OUTPUT"', "")

            def mode_of(event, ref):
                r = subprocess.run([bash, "-s"], input=f"EVENT='{event}'\nREF='{ref}'\n{script}\n", capture_output=True, text=True)
                out = [l[5:] for l in r.stdout.splitlines() if l.startswith("mode=")]
                return (r.returncode, out[0] if out else None)

            table = [
                ("push", "refs/tags/v0.0.2-rc.1", (0, "release")), ("push", "refs/tags/v1.2.3", (0, "release")),
                ("workflow_dispatch", "refs/tags/v0.0.2", (1, None)), ("pull_request", "refs/tags/v0.0.2", (1, None)),
                ("schedule", "refs/tags/v0.0.2", (1, None)), ("release", "refs/tags/v0.0.2", (1, None)),
                ("push", "refs/tags/x1", (1, None)), ("push", "refs/tags/rehearsal", (1, None)), ("workflow_dispatch", "refs/tags/rehearsal", (1, None)),
                ("push", "refs/tags/", (1, None)), ("push", "refs/heads/main", (0, "unsigned")), ("push", "refs/heads/task/e7-3d", (0, "unsigned")),
                ("pull_request", "refs/pull/7/merge", (0, "unsigned")), ("workflow_dispatch", "refs/heads/task/e7-3d", (0, "rehearsal")),
                ("workflow_dispatch", "refs/heads/v1.0", (0, "rehearsal")), ("push", "refs/heads/v1.0", (0, "unsigned")),
                ("push", "refs/heads/tags/v1", (0, "unsigned")), ("schedule", "refs/heads/main", (1, None)),
                ("workflow_run", "refs/heads/main", (1, None)), ("release", "refs/heads/main", (1, None)),
            ]
            bad = [(e, r, got, want) for e, r, want in table if (got := mode_of(e, r)) != want]
            check(f"the mode step over {len(table)} (event, ref) pairs: a tag push is release, nothing else is" + (f" (wrong: {bad})" if bad else ""), not bad)
            check("no branch ref gives the release and no tag ref gives the rehearsal",
                  all(not (r.startswith("refs/heads/") or r.startswith("refs/pull/")) or want[1] != "release" for _, r, want in table)
                  and all(not r.startswith("refs/tags/") or want[1] != "rehearsal" for _, r, want in table))

        # check_identity and check_release over a scratch repository.
        def idrepo(**over):
            r = repo(**{k: v for k, v in over.items() if k in ("version", "workers", "tauri", "shell", "key")})
            (r / "scripts").mkdir()
            prod = {"subject": "CN=Some Body, O=Some Body, C=CA", "issuer_pattern": r"CN=Microsoft ID Verified CS (EOC|AOC) CA \d\d, O=Microsoft Corporation, C=US",
                    "root_sha256": "5367f20c7ade0e2bca790915056d086b720c33c1fa2a2661acf787e3292e1270",
                    "ekus": ["1.3.6.1.4.1.311.97.1.0", "1.3.6.1.5.5.7.3.3", "1.3.6.1.4.1.311.97.9.9.9.9"]}
            prod.update(over.get("prod", {}))
            reh = {"subject": "CN=Some Body(TEST ONLY), O=Some Body, C=CA", "root_sha256": "41" * 32,
                   "ekus": ["1.3.6.1.5.5.7.3.3", "1.3.6.1.4.1.311.10.3.13", "1.3.6.1.4.1.311.97.1.2.1.2.3"]}
            (r / "scripts/signing-identity.json").write_text(json.dumps(prod), encoding="utf-8")
            (r / "scripts/signing-identity-rehearsal.json").write_text(json.dumps(reh), encoding="utf-8")
            (r / "scripts/release-identity.env").write_text(f"PRODUCTION_CN=Some Body\nREHEARSAL_TEST_ROOT_SHA256={'41' * 32}\n", encoding="utf-8")
            return r

        check("a complete production identity passes", check_identity(idrepo())[1] == [])
        for name, prod, expect in [
            ("an empty subject", {"subject": ""}, "subject is empty"),
            ("another CN", {"subject": "CN=Someone Else, O=X"}, "PRODUCTION_CN"),
            ("the rehearsal's subject", {"subject": "CN=Some Body(TEST ONLY), O=Some Body, C=CA"}, "PRODUCTION_CN"),
            ("no root", {"root_sha256": ""}, "root_sha256"),
            ("a short root", {"root_sha256": "5367"}, "root_sha256"),
            ("the test root", {"root_sha256": "41" * 32}, "test root"),
            ("no issuer pin", {"issuer_pattern": ""}, "neither issuer nor issuer_pattern"),
            ("a broken pattern", {"issuer_pattern": "("}, "regular expression"),
            ("no code signing EKU", {"ekus": ["1.3.6.1.4.1.311.97.1.0", "1.3.6.1.4.1.311.97.9.9.9.9", "1.2.3"]}, "lacks 1.3.6.1.5.5.7.3.3"),
            ("no Public Trust marker", {"ekus": ["1.3.6.1.5.5.7.3.3", "1.3.6.1.4.1.311.97.9.9.9.9", "1.2.3"]}, "lacks 1.3.6.1.4.1.311.97.1.0"),
            ("no profile OID", {"ekus": ["1.3.6.1.4.1.311.97.1.0", "1.3.6.1.5.5.7.3.3"]}, "exactly one"),
            ("two profile OIDs", {"ekus": ["1.3.6.1.4.1.311.97.1.0", "1.3.6.1.5.5.7.3.3", "1.3.6.1.4.1.311.97.9.9", "1.3.6.1.4.1.311.97.8.8"]}, "exactly one"),
            ("the rehearsal's profile OID", {"ekus": ["1.3.6.1.4.1.311.97.1.0", "1.3.6.1.5.5.7.3.3", "1.3.6.1.4.1.311.97.1.2.1.2.3"]}, "rehearsal's"),
            ("the Test profile's EKU", {"ekus": ["1.3.6.1.4.1.311.97.1.0", "1.3.6.1.5.5.7.3.3", "1.3.6.1.4.1.311.97.9.9", "1.3.6.1.4.1.311.10.3.13"]}, "Test profile"),
        ]:
            errs = check_identity(idrepo(prod=prod))[1]
            check(f"{name} fails the identity check ({errs[0] if errs else 'no error'})", any(expect in e for e in errs))
        r = idrepo(version="0.0.2-rc.1", workers="0.0.2-rc.1", tauri="0.0.2-rc.1", shell="0.0.2-rc.1")
        check("the pre-release tag with a placeholder key passes", check_release(r, "refs/tags/v0.0.2-rc.1", "0.0.2-rc.1")[1] == [])
        for name, rr, ref, v, expect in [
            ("a ref of another version", r, "refs/tags/v0.0.2-rc.2", "0.0.2-rc.1", "is not refs/tags/v0.0.2-rc.1"),
            ("a branch ref", r, "refs/heads/main", "0.0.2-rc.1", "is not refs/tags"),
            ("a version that is not the workspace's", r, "refs/tags/v0.0.3-rc.1", "0.0.3-rc.1", "not the workspace's"),
            ("build metadata", idrepo(version="0.0.2+b", workers="0.0.2+b", tauri="0.0.2+b", shell="0.0.2+b"), "refs/tags/v0.0.2+b", "0.0.2+b", "MAJOR.MINOR.PATCH"),
            ("another pre-release label", idrepo(version="0.0.2-beta.1", workers="0.0.2-beta.1", tauri="0.0.2-beta.1", shell="0.0.2-beta.1"), "refs/tags/v0.0.2-beta.1", "0.0.2-beta.1", "MAJOR.MINOR.PATCH"),
            ("a final version with the placeholder key", idrepo(version="0.0.2", workers="0.0.2", tauri="0.0.2", shell="0.0.2"), "refs/tags/v0.0.2", "0.0.2", "placeholder"),
            ("an unpinned identity", idrepo(version="0.0.2-rc.1", workers="0.0.2-rc.1", tauri="0.0.2-rc.1", shell="0.0.2-rc.1", prod={"subject": ""}), "refs/tags/v0.0.2-rc.1", "0.0.2-rc.1", "subject is empty"),
        ]:
            errs = check_release(rr, ref, v)[1]
            check(f"{name} fails the release check ({errs[0] if errs else 'no error'})", any(expect in e for e in errs))
        check("a final version with a real key passes",
              check_release(idrepo(version="0.0.2", workers="0.0.2", tauri="0.0.2", shell="0.0.2", key="RWS-real"), "refs/tags/v0.0.2", "0.0.2")[1] == [])
        lines, errs = check_identity(Path(__file__).resolve().parent.parent)
        check(f"the repository's production identity is complete ({lines[0] if lines else errs})", errs == [])

    if failures:
        print(f"e7-preflight self-test: {len(failures)} failed", file=sys.stderr)
        return 1
    print("e7-preflight self-test: all passed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
