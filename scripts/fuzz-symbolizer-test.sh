#!/usr/bin/env bash
# Test of the Fuzz workflow's "llvm-symbolizer" step: the step's own shell block is extracted from
# .github/workflows/fuzz.yml and run against a temporary directory of fake executables standing in
# for /usr/lib/llvm-*/bin and /usr/bin (the LPK_SYM_* variables point the block there).
#   bash scripts/fuzz-symbolizer-test.sh
# Writes only to a temporary directory it removes; never installs anything.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
wf="$here/../.github/workflows/fuzz.yml"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
fails=0

# The block: the lines under the step's "run: |" up to the next "- name:" line, de-indented.
py=python3; command -v python3 >/dev/null 2>&1 || py=python
"$py" -I - "$wf" "$tmp/step.sh" <<'EOF'
import sys
lines = open(sys.argv[1], newline="").read().splitlines()
i = next(n for n, l in enumerate(lines) if "name: llvm-symbolizer" in l)
j = next(n for n in range(i, len(lines)) if lines[n].strip() == "run: |")
out = []
for l in lines[j + 1:]:
    if l.strip().startswith("- name:"):
        break
    out.append(l[10:] if l.startswith(" " * 10) else l.strip())
open(sys.argv[2], "w", newline="\n").write("\n".join(out) + "\n")
EOF

mk() { mkdir -p "$(dirname "$1")"; printf '#!/bin/sh\nexit 0\n' > "$1"; chmod +x "$1"; }

# run_case <name> <lookup name> <want ASAN path or NONE> ; roots in $tmp/lib and $tmp/bin
run_case() {
  local name="$1" lookup="$2" want="$3" out rc=0
  local env_file="$tmp/env-$name" apt_env=(LPK_SYM_NO_APT=1)
  [ -z "${APT_CASE:-}" ] || apt_env=(LPK_SYM_APT=on)
  : > "$env_file"
  out="$(env -i PATH="$tmp/path:$PATH" LPK_SYM_LIB_DIR="$tmp/lib" LPK_SYM_BIN_DIR="$tmp/bin" \
    LPK_SYM_LOOKUP="$lookup" "${apt_env[@]}" GITHUB_ENV="$env_file" \
    bash -e "$tmp/step.sh" 2>&1)" || rc=$?
  printf '%s\n' "$out" > "$tmp/out-$name"
  local got
  got="$(sed -n 's/^ASAN_SYMBOLIZER_PATH=//p' "$env_file")"
  [ -n "$got" ] || got=NONE
  local ok=1
  [ "$rc" = 0 ] || ok=0
  [ "$got" = "$want" ] || ok=0
  if [ "$want" = NONE ]; then
    case "$out" in *"::warning::no llvm-symbolizer found"*) ;; *) ok=0 ;; esac
  fi
  if [ "$ok" = 1 ]; then echo "ok   $name"; else
    echo "FAIL $name (exit $rc)"; echo "     want: $want"; echo "     got:  $got"; echo "$out" | sed 's/^/     | /'
    fails=$((fails + 1))
  fi
}

mkdir -p "$tmp/path" "$tmp/lib" "$tmp/bin"

# 1. none anywhere: warning, exit 0, no variable.
run_case none fake-sym-absent NONE

# 2. numeric, not lexical: llvm-9 < llvm-18 (lexically "9" > "18"); both layouts.
mk "$tmp/lib/llvm-9/bin/llvm-symbolizer"
mk "$tmp/lib/llvm-18/bin/llvm-symbolizer"
mk "$tmp/bin/llvm-symbolizer-10"
run_case numeric fake-sym-absent "$tmp/lib/llvm-18/bin/llvm-symbolizer"

# 3. the /usr/bin form wins when it is the highest.
mk "$tmp/bin/llvm-symbolizer-20"
run_case bin-highest fake-sym-absent "$tmp/bin/llvm-symbolizer-20"

# 4. one on PATH beats the directories.
mk "$tmp/path/fake-sym"
run_case on-path fake-sym "$tmp/path/fake-sym"

# 5. a non-executable candidate is never chosen.
rm -rf "$tmp/lib" "$tmp/bin" "$tmp/path/fake-sym"; mkdir -p "$tmp/lib" "$tmp/bin"
mkdir -p "$tmp/lib/llvm-30/bin"; : > "$tmp/lib/llvm-30/bin/llvm-symbolizer"; chmod -x "$tmp/lib/llvm-30/bin/llvm-symbolizer"
mk "$tmp/lib/llvm-14/bin/llvm-symbolizer"
if [ -x "$tmp/lib/llvm-30/bin/llvm-symbolizer" ]; then
  echo "skip non-executable case (this file system keeps every file executable)"
else
  run_case not-executable fake-sym-absent "$tmp/lib/llvm-14/bin/llvm-symbolizer"
fi

# 6. none anywhere and apt is tried: a fake sudo that exits 100 (the 2026-11-27 failure) must not fail the step.
rm -rf "$tmp/lib" "$tmp/bin"; mkdir -p "$tmp/lib" "$tmp/bin"
printf '#!/bin/sh\necho "fake sudo: $*" >&2\nexit 100\n' > "$tmp/path/sudo"; chmod +x "$tmp/path/sudo"
APT_CASE=1 run_case apt-fails fake-sym-absent NONE
case "$(cat "$tmp/out-apt-fails" 2>/dev/null)" in *"apt-get update failed"*"apt-get install llvm failed"*) echo "ok   apt-fails warnings" ;; *) echo "FAIL apt-fails warnings"; fails=$((fails + 1)) ;; esac
rm -f "$tmp/path/sudo"

if [ "$fails" -ne 0 ]; then echo "$fails failed"; exit 1; fi
echo "all passed"
