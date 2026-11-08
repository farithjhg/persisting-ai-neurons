#!/usr/bin/env bash
# Delete orphan files (Python caches + OS cruft). They regenerate automatically.
# Never descends into .git, .venv, node_modules or worktrees (.worktrees, .claude/worktrees):
# other checkouts and the virtualenv are not ours to clean. Run from anywhere.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

skip=( \( -name .git -o -name .venv -o -name node_modules -o -name .worktrees -o -path "$ROOT/.claude/worktrees" \) -prune -o )

find "$ROOT" "${skip[@]}" \
  \( -name "__pycache__" -o -name ".pytest_cache" \) -type d -prune -print -exec rm -rf {} +

find "$ROOT" "${skip[@]}" \
  \( -name "*.pyc" -o -name ".DS_Store" \) -type f -print -exec rm -f {} +

echo "Done."
