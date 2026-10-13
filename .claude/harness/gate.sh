#!/usr/bin/env bash
# Stop hook. Inert unless .harness/active exists in the project.
cd "${CLAUDE_PROJECT_DIR:-$PWD}" 2>/dev/null || exit 0
input=$(cat)
H=.harness; MAX=${HARNESS_MAX_RETRIES:-3}
[ -f $H/active ] || exit 0
h() { if command -v sha256sum >/dev/null; then sha256sum "$@"; else shasum -a 256 "$@"; fi; }

grep -q '^State: BLOCKED' $H/STATUS.md 2>/dev/null && exit 0   # handing back is always allowed
printf '%s' "$input" | grep -Eq '"stop_hook_active"[[:space:]]*:[[:space:]]*true' \
  || echo 0 > $H/attempts                                        # fresh turn → reset counter
n=$(cat $H/attempts 2>/dev/null || echo 0)

fail() {
  n=$((n+1)); echo "$n" > $H/attempts
  [ "$n" -ge "$MAX" ] && { echo "harness: gate failed ${MAX}x, handing back to human" >&2; exit 0; }
  { echo "HARNESS GATE ($n/$MAX): $1"
    echo "Keep working, or set 'State: BLOCKED: <reason>' in .harness/STATUS.md."; } >&2
  exit 2
}

h -c $H/.approved >/dev/null 2>&1 || fail "dod.sh or GOAL.md changed after approval."
bash $H/dod.sh > $H/dod.log 2>&1 || fail "dod.sh is red:
$(tail -n 30 $H/dod.log)"

grep -q '^State: COMPLETE' $H/STATUS.md && rm -f $H/active        # green + COMPLETE → disarm
exit 0
