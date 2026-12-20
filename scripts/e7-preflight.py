"""E7-2 (release.yml's preflight job): the checks before anything is built.

    python -I scripts/e7-preflight.py version [--repo <root>]
    python -I scripts/e7-preflight.py workflow <file>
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

Each check exits 1 naming every failure. The standard library only (tomllib: Python 3.11 or later).
"""

import json
import re
import sys
import tempfile
import tomllib
from pathlib import Path

PLACEHOLDER_RE = re.compile(r'pub const PLACEHOLDER_KEY: &str = "([^"]*)";')
USES_RE = re.compile(r"^\s*(?:-\s+)?uses:\s*(?P<value>[^\s#]+)\s*(?:#\s*(?P<comment>.*))?$")
PINNED_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_./-]+)?@[0-9a-f]{40}$")
TAG_RE = re.compile(r"^v\d+(?:\.\d+)*\S*$")
SIGNING_JOB = "sign"
MODE_JOB = "preflight"
SIGNING_ENVIRONMENT = "environment: ${{ needs.preflight.outputs.mode == 'rehearsal' && 'rehearsal' || '' }}"
SIGNING_IF = "if: ${{ needs.preflight.outputs.mode == 'rehearsal' }}"
MODE_OUTPUT = "mode: ${{ steps.mode.outputs.mode }}"
REHEARSAL_IF = "if: needs.preflight.outputs.mode == 'rehearsal'"
MODE_ENV = "MODE: ${{ needs.preflight.outputs.mode }}"
IDENTITY_LINE = re.compile(r"^rehearsal\) identity=scripts/signing-identity-rehearsal\.json ;;$")
SIGNING_SECRETS = {"AZURE_CLIENT_ID", "AZURE_TENANT_ID", "AZURE_SUBSCRIPTION_ID", "ARTIFACT_SIGNING_ENDPOINT",
                   "ARTIFACT_SIGNING_ACCOUNT", "ARTIFACT_SIGNING_PROFILE"}
# The whole mode step (E7-3 part 2b-1, fix 1): its text is committed here, so no edit of its body passes.
MODE_STEP = [
    "- name: The mode (unsigned | rehearsal)",
    "id: mode",
    "env:",
    "EVENT: ${{ github.event_name }}",
    "REF: ${{ github.ref }}",
    "run: |",
    "set -euo pipefail",
    'case "$REF" in',
    'refs/tags/*) echo "no mode for a tag ref until part 2b-2 ($REF)"; exit 1 ;;',
    "esac",
    'case "$EVENT" in',
    "push|pull_request) mode=unsigned ;;",
    "workflow_dispatch) mode=rehearsal ;;",
    '*) echo "no mode for the event $EVENT"; exit 1 ;;',
    "esac",
    'echo "mode: $mode (event $EVENT)"',
    'echo "mode=$mode" >> "$GITHUB_OUTPUT"',
]
# Anything that trusts the test root belongs to the rehearsal mode, wherever it appears.
TEST_ROOT_WORDS = re.compile(r"e7-test-root\.py|Import-Certificate|LocalMachine[\\/]Root|test-root\.cer|certutil", re.I)
MODE_ASSIGN = re.compile(r"(^|[\s;(&|])(mode|MODE)=")
FORBIDDEN = [
    (re.compile(r"(^|[^A-Za-z0-9_-])environment\s*:"), "an `environment:` key"),
    (re.compile(r"\bsecrets\b"), "`secrets`"),
    (re.compile(r"id-token"), "`id-token`"),
]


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


def permissions_ok(block_lines, signing=False):
    """block_lines: the `permissions:` line and its indented lines. True when the block is `contents: read` only (the
    signing job's: `contents: read` and `id-token: write`)."""
    first = strip_comment(block_lines[0][1]).split(":", 1)[1].strip()
    body = [strip_comment(l).strip() for _, l in block_lines[1:]]
    body = [b for b in body if b]
    if signing:
        return first == "" and sorted(body) == ["contents: read", "id-token: write"]
    return first == "" and body == ["contents: read"]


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
            if in_signing and what.startswith("`id-token`") and line.strip() == "id-token: write":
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
        if not permissions_ok(block, jobs[n - 1] == SIGNING_JOB):
            errors.append(f"{path}:{n}: a permissions block that is not `contents: read` alone")
    if uses == 0:
        errors.append(f"{path}: no `uses:` line (is this a workflow?)")
    if Path(path).name == "release.yml":
        errors += release_rules(path, lines, jobs)
    return [f"workflow: {path}: {uses} uses: lines pinned, permissions contents: read, environment, secrets and id-token only in the signing job"], errors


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


def release_rules(path, lines, jobs):
    """The mode and the signing job (E7-3 part 2b-1): see the module docstring."""
    errors = []
    code = [(n, l) for n, l in enumerate(lines, 1) if not l.lstrip().startswith("#")]
    stripped = {n: l.strip() for n, l in code}
    names = set(j for j in jobs if j)
    if SIGNING_JOB not in names:
        errors.append(f"{path}: no `{SIGNING_JOB}` job")
    if MODE_JOB not in names:
        errors.append(f"{path}: no `{MODE_JOB}` job")
    # The mode output and its step, in the preflight job.
    pre = [stripped[n] for n, _ in code if jobs[n - 1] == MODE_JOB]
    mode_steps = [st for st in steps_of(lines, jobs) if st[0] == MODE_JOB
                  and any(l.strip() == "id: mode" for _, l in st[2])]
    if len(mode_steps) != 1:
        errors.append(f"{path}: {len(mode_steps)} steps with `id: mode` in the {MODE_JOB} job, expected one")
    else:
        body = [l.strip() for _, l in mode_steps[0][2] if l.strip() and not l.lstrip().startswith("#")]
        if body != MODE_STEP:
            first = next((f"{a!r} against {b!r}" for a, b in zip(body, MODE_STEP) if a != b),
                         f"{len(body)} lines against {len(MODE_STEP)}")
            errors.append(f"{path}:{mode_steps[0][1]}: the mode step is not the committed text (first difference: {first})")
    mode_lines = {n for st in mode_steps for n, _ in st[2]}
    for n, l in code:
        if n not in mode_lines and MODE_ASSIGN.search(l):
            errors.append(f"{path}:{n}: an assignment to mode/MODE outside the mode step: {l.strip()}")
    if MODE_OUTPUT not in pre:
        errors.append(f"{path}: the {MODE_JOB} job lacks the output line `{MODE_OUTPUT}`")
    if not any(re.match(r"^(- )?id: mode$", x) for x in pre):
        errors.append(f"{path}: the {MODE_JOB} job has no step `id: mode`")
    # The signing job runs in the rehearsal mode alone.
    sign = [stripped[n] for n, _ in code if jobs[n - 1] == SIGNING_JOB]
    if SIGNING_JOB in names and SIGNING_IF not in sign:
        errors.append(f"{path}: the {SIGNING_JOB} job lacks the line `{SIGNING_IF}`")
    if SIGNING_JOB in names and SIGNING_ENVIRONMENT not in sign:
        errors.append(f"{path}: the {SIGNING_JOB} job lacks the line `{SIGNING_ENVIRONMENT}`")
    # The event is tested once, in the mode step.
    for n, l in code:
        if "github.event_name" in l and jobs[n - 1] not in (MODE_JOB, None):
            errors.append(f"{path}:{n}: `github.event_name` outside the {MODE_JOB} job (the mode is keyed once): {l.strip()}")
        if "--allow-unpinned" in l:
            errors.append(f"{path}:{n}: `--allow-unpinned` in a release workflow: {l.strip()}")
    # Steps: the test root and the rehearsal identity belong to the rehearsal mode.
    for job, first, body in steps_of(lines, jobs):
        text = [(n, l.strip()) for n, l in body if not l.lstrip().startswith("#")]
        flat = [t for _, t in text]
        word = next((TEST_ROOT_WORDS.search(t).group(0) for t in flat if TEST_ROOT_WORDS.search(t)), None)
        if word and REHEARSAL_IF not in flat:
            errors.append(f"{path}:{first}: a step that uses `{word}` (the test root) lacks `{REHEARSAL_IF}`")
        for n, t in text:
            if "signing-identity-rehearsal.json" in t:
                if not IDENTITY_LINE.match(t):
                    errors.append(f"{path}:{n}: the rehearsal identity file outside a `rehearsal) identity=... ;;` line: {t}")
                if 'case "$MODE" in' not in flat or MODE_ENV not in flat:
                    errors.append(f"{path}:{n}: the rehearsal identity is chosen in a step without `case \"$MODE\" in` and `{MODE_ENV}`")
        joined = " ".join(flat)
        if "e7-verify-signatures.py" in joined and "--identity" in joined and '--mode "$MODE"' not in joined:
            errors.append(f"{path}:{first}: a verifier call with --identity lacks `--mode \"$MODE\"`")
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

RELEASE = """\
name: Release
on:
  workflow_dispatch:
permissions:
  contents: read
jobs:
  preflight:
    runs-on: ubuntu-24.04
    outputs:
      mode: ${{ steps.mode.outputs.mode }}
    steps:
      - uses: actions/checkout@0123456789abcdef0123456789abcdef01234567 # v6.0.1
@@MODE@@
  sign:
    runs-on: ubuntu-24.04
    needs: [preflight]
    if: ${{ needs.preflight.outputs.mode == 'rehearsal' }}
    environment: ${{ needs.preflight.outputs.mode == 'rehearsal' && 'rehearsal' || '' }}
    permissions:
      contents: read
      id-token: write
    steps:
      - run: echo ok
        env:
          X: ${{ secrets.AZURE_CLIENT_ID }}
  assemble:
    runs-on: ubuntu-24.04
    needs: [preflight, sign]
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
          python -I scripts/e7-verify-signatures.py d --identity "$identity" --mode "$MODE"
          echo verified
"""


def mode_yaml():
    """MODE_STEP as the workflow indents it (the step at six spaces)."""
    out = []
    for l in MODE_STEP:
        if l.startswith("- name"):
            ind = 6
        elif l in ("id: mode", "env:", "run: |"):
            ind = 8
        elif l.startswith(("refs/tags", "push|", "workflow_dispatch)", "*)")):
            ind = 12
        else:
            ind = 10
        out.append(" " * ind + l)
    return "\n".join(out)


RELEASE = RELEASE.replace("@@MODE@@", mode_yaml())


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
            "  sign:\n    runs-on: ubuntu-24.04\n    environment: ${{ needs.preflight.outputs.mode == 'rehearsal' && 'rehearsal' || '' }}\n"
            "    permissions:\n      contents: read\n      id-token: write\n    steps:\n      - run: echo ok\n"
            "        env:\n          X: ${{ secrets.AZURE_CLIENT_ID }}\n")
        check("the signing job as part 2a allows it passes", wf(GOOD + sign_job, "signing") == [])
        for name, text, expect in [
            ("the release environment in the signing job", (GOOD + sign_job).replace("'rehearsal'", "'release'"), "environment"),
            ("another secret in the signing job", (GOOD + sign_job).replace("AZURE_CLIENT_ID", "OTHER"), "secrets."),
            ("id-token in another job", GOOD + sign_job.replace("sign:", "other:"), "id-token"),
            ("the part 2a environment expression", (GOOD + sign_job).replace("needs.preflight.outputs.mode", "github.event_name"), "environment"),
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
            ("the sign job without its if", RELEASE.replace("    if: ${{ needs.preflight.outputs.mode == 'rehearsal' }}\n", ""), "lacks the line `if:"),
            ("the sign job's if on the event", RELEASE.replace("    if: ${{ needs.preflight.outputs.mode == 'rehearsal' }}", "    if: ${{ github.event_name == 'workflow_dispatch' }}"), "lacks the line `if:"),
            ("the sign job's environment on the event",
             RELEASE.replace("environment: ${{ needs.preflight.outputs.mode == 'rehearsal' && 'rehearsal' || '' }}",
                             "environment: ${{ github.event_name == 'workflow_dispatch' && 'rehearsal' || '' }}"), "environment"),
            ("the sign job's environment for a release", RELEASE.replace("&& 'rehearsal' || ''", "&& 'rehearsal' || 'release'"), "environment"),
            ("the event tested in another job", RELEASE.replace("echo verified", "echo ${{ github.event_name }}"), "keyed once"),
            ("the test root without the rehearsal condition", RELEASE.replace("        if: needs.preflight.outputs.mode == 'rehearsal'\n", ""), "e7-test-root.py` (the test root) lacks"),
            ("the test root under SIGN", RELEASE.replace("if: needs.preflight.outputs.mode == 'rehearsal'", "if: env.SIGN == '1'"), "e7-test-root.py` (the test root) lacks"),
            ("the rehearsal identity chosen without the mode",
             RELEASE.replace("rehearsal) identity=scripts/signing-identity-rehearsal.json ;;", "identity=scripts/signing-identity-rehearsal.json"), "outside a"),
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
            ("the tag refusal deleted from the mode step",
             RELEASE.replace('          case "$REF" in\n            refs/tags/*) echo "no mode for a tag ref until part 2b-2 ($REF)"; exit 1 ;;\n          esac\n', ""),
             "not the committed text"),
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
    if failures:
        print(f"e7-preflight self-test: {len(failures)} failed", file=sys.stderr)
        return 1
    print("e7-preflight self-test: all passed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
