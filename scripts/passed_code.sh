#!/usr/bin/env bash
# Print the newest commit on main whose code passed every check; nothing when none is recorded yet.
# site.yml's `passed` job records it as a GitHub deployment. Needs: GH_TOKEN, GITHUB_REPOSITORY.
# Why: docs/DESIGN.md#only-code-that-passed-goes-live
set -euo pipefail

gh api "repos/$GITHUB_REPOSITORY/deployments?environment=passed-code&per_page=1" --jq '.[0].sha // empty'
