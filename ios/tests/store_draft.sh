#!/bin/bash
# Stores files in a draft release of this repository (a draft is only visible to people with write access and does not use the artifact quota).
#   GH_TOKEN=... GITHUB_REPOSITORY=owner/name store_draft.sh draft-name commit file ...
set -euo pipefail
name="$1"; commit="$2"; shift 2
options=(-sS --fail-with-body --retry 4 --retry-all-errors --max-time 300 -H "Authorization: Bearer $GH_TOKEN" -H "Accept: application/vnd.github+json")
answer="$(curl "${options[@]}" -X POST "https://api.github.com/repos/$GITHUB_REPOSITORY/releases" -d "{\"tag_name\":\"$name\",\"name\":\"$name\",\"target_commitish\":\"$commit\",\"draft\":true}")"
id="$(printf '%s' "$answer" | grep -m1 -oE '"id": *[0-9]+' | head -1 | grep -oE '[0-9]+')"
for f in "$@"; do
  # Each attempt uses its own name: if one drops halfway, the next one does not clash with what it left behind.
  for try in 1 2 3; do
    n="$(basename "$f")"; [ $try -gt 1 ] && n="$try-$n"
    if curl "${options[@]}" --retry 0 -H "Content-Type: application/octet-stream" --data-binary "@$f" "https://uploads.github.com/repos/$GITHUB_REPOSITORY/releases/$id/assets?name=$n" | grep -oE '"(size|state|digest)": *("[^"]*"|[0-9]+)'; then echo "stored: $n (draft $id)"; continue 2; fi
    sleep 5
  done
  echo "could not store $f"; exit 1
done
