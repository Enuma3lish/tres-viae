#!/usr/bin/env bash
# A docs-only push may advance main while this release is in Cloud Build.
set -euo pipefail
revision=$1
remote=$2
[[ "$revision" =~ ^[0-9a-f]{40}$ ]]
git ls-remote --exit-code "$remote" refs/heads/main > main-ref
read -r head ref < main-ref
[[ "$head" =~ ^[0-9a-f]{40}$ && "$ref" == refs/heads/main ]]
if [[ "$head" != "$revision" ]]; then
  # Cloud Build's Git checkout may be shallow or have no .git directory.
  mirror=$(mktemp -d)
  git init --quiet --bare "$mirror"
  git -C "$mirror" fetch --quiet --no-tags --depth=1 "$remote" "$revision" "$head"
  # Include both sides of moves, even if a file moved into docs/.
  git -C "$mirror" diff --no-renames --name-only -z "$revision" "$head" > main-changes
fi
