#!/usr/bin/env bash
set -euo pipefail
cd "${CLAUDE_PROJECT_DIR:-$PWD}"
[ -x .harness/dod.sh ] || { echo "no executable .harness/dod.sh"; exit 1; }
h() { if command -v sha256sum >/dev/null; then sha256sum "$@"; else shasum -a 256 "$@"; fi; }
h .harness/dod.sh .harness/GOAL.md > .harness/.approved
echo 0 > .harness/attempts
sed -i.bak 's/^State: PLANNING/State: IN_PROGRESS/' .harness/STATUS.md && rm -f .harness/STATUS.md.bak
touch .harness/active
echo "Harness armed. Tell Claude: go."
