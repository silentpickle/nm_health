#!/usr/bin/env bash
# Build the site with the code that is live and with this code, on the same data, and say which pages differ.
# Usage: scripts/compare_pages.sh [live-commit] (default: origin/main). Reports only; an intended change is fine.
# Fails when this code can't build the site. Writes page_changes.diff.
# Why: docs/DESIGN.md#only-code-that-passed-goes-live
set -euo pipefail
cd "$(dirname "$0")/.."

readonly DIFF_FILE="page_changes.diff"
readonly MOST_LISTED=50
readonly SUMMARY="${GITHUB_STEP_SUMMARY:-/dev/stdout}"
WORK="$(mktemp -d)"
readonly WORK

clean_up() {
  git worktree remove --force "$WORK/before" 2>/dev/null || true
  rm -rf "$WORK"
}
trap clean_up EXIT

# Where this code left the live code. On main itself that can be this very commit: then compare with its parent.
starting_point() {
  local base
  base="$(git merge-base HEAD "$1")"
  if [ "$base" = "$(git rev-parse HEAD)" ]; then
    base="$(git rev-parse HEAD^)"
  fi
  echo "$base"
}

build() {
  (cd "$1" && uv run --frozen --no-dev nm-health site) >"$2" 2>&1
}

report() {
  local before="$1" changed
  changed="$(git diff --no-index --name-status "$WORK/before/site" site | sed "s|$WORK/before/site/||g; s|site/||g" || true)"
  if [ -z "$changed" ]; then
    echo "No page changed (compared with ${before:0:7})." >>"$SUMMARY"
    return
  fi
  git diff --no-index "$WORK/before/site" site >"$DIFF_FILE" || true
  local count
  count="$(wc -l <<<"$changed" | tr -d ' ')"
  echo "::warning title=Site pages changed::$count files on the site change (compared with ${before:0:7}). Check they are the ones you meant."
  {
    echo "## $count site files change (compared with ${before:0:7})"
    echo
    echo '```'
    head -n "$MOST_LISTED" <<<"$changed"
    echo '```'
    echo "M changed, A added, D removed. The first $MOST_LISTED are listed; $DIFF_FILE has every change."
  } >>"$SUMMARY"
}

main() {
  local before
  before="$(starting_point "${1:-origin/main}")"
  git worktree add --quiet --detach "$WORK/before" "$before"
  rm -rf "$WORK/before/data"
  cp -R data "$WORK/before/data"
  build "$WORK/before" "$WORK/before.log" &
  local before_build=$!
  build . "$WORK/after.log" || { cat "$WORK/after.log"; echo "This code can't build the site."; exit 1; }
  if ! wait "$before_build"; then
    tail -n "$MOST_LISTED" "$WORK/before.log"
    echo "::warning title=Pages not compared::The earlier code (${before:0:7}) could not build the site."
    return
  fi
  report "$before"
}

main "$@"
