#!/bin/sh
# Only public aggregates enter the static page. Never pass contributor profiles to the renderer.
set -eu
repo="repos/${GITHUB_REPOSITORY:-ilovepixelart/code-factory}"
pages=$(gh api "$repo/releases" --paginate --slurp)
release=$(printf '%s' "$pages" | jq -c 'flatten | map(select(.draft == false)) | max_by(.published_at) | {tag_name, prerelease}')
# A temporarily unavailable stats endpoint should not block release publication.
stars=$(gh api "$repo" --jq .stargazers_count) || stars=null
contributors=null
if users=$(gh api "$repo/contributors?per_page=100" --paginate --slurp); then
  contributors=$(printf '%s' "$users" | jq 'flatten | map(select(.type == "User")) | length')
fi
latest=$(gh api "$repo/commits?per_page=1" --jq '.[0].commit.committer.date[:10]') || latest=''
printf '%s' "$release" | jq -c --argjson stars "${stars:-null}" --argjson contributors "${contributors:-null}" --arg latest "$latest" '. + {stars: $stars, contributors: $contributors, latest: $latest}'
