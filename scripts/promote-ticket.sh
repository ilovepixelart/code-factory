#!/bin/sh
# Open a draft GitHub promotion from a ticket in a disposable clone.
set -eu
number=${1:?usage: promote-ticket.sh PR_NUMBER TARGET_BRANCH [--before-merge]}
target=${2:?missing target branch}
case "$number" in ''|*[!0-9]*) exit 2;; esac
case "$#:${3:-}" in
    2:) early=0;;
    3:--before-merge) early=1; [ "$target" = test ] || exit 2;;
    *) exit 2;;
esac
git check-ref-format --branch "$target" >/dev/null
origin=$(git remote get-url origin)
repo=$(gh repo view "$origin" --json nameWithOwner --jq .nameWithOwner)
open_ticket() {
    gh pr view "$number" --repo "$repo" --json state,isCrossRepository,headRefOid,baseRefOid,baseRefName \
        --jq 'select(.state == "OPEN" and .isCrossRepository == false and .baseRefName != "test") | .baseRefOid + ":" + .headRefOid'
}
if [ "$early" = 1 ]; then
    pair=$(open_ticket)
    base=${pair%:*}
    head=${pair#*:}
    case "$base$head" in *[!a-f0-9]*) exit 1;; esac
    [ "${#base}" = 40 ] && [ "${#head}" = 40 ] && [ "$base" != "$head" ] ||
        { echo "Expected an open same-repository PR against a different branch" >&2; exit 1; }
    branch="preview/$target/pr-$number-$head"
else
    state=$(gh pr view "$number" --repo "$repo" --json state --jq .state)
    [ "$state" = MERGED ] || { echo "Ticket PR must be merged" >&2; exit 1; }
    branch="promotion/$target/pr-$number"
fi
temp=$(mktemp -d)
trap 'rm -rf "$temp"' EXIT
git clone --quiet --single-branch --branch "$target" -- "$origin" "$temp/repo"
cd "$temp/repo"
existing=$(gh pr list --repo "$repo" --head "$branch" --base "$target" --state all --json url --jq '.[0].url // empty')
if [ -n "$existing" ]; then echo "$existing"; exit 0; fi
git switch --create "$branch"
if [ "$early" = 1 ]; then
    git fetch --quiet origin "$base" "$head"
    git diff --binary "$base...$head" > "$temp/ticket.patch"
else
    merge=$(gh pr view "$number" --repo "$repo" --json mergeCommit --jq .mergeCommit.oid)
    git fetch --quiet origin "$merge"
    if ! git rev-parse --verify --quiet "$merge^2" >/dev/null; then
        # A multi-commit rebase and a squash cannot be distinguished by parent count.
        # Accept a single-parent result only for a single-commit ticket.
        count=$(gh api "repos/$repo/pulls/$number" --jq .commits)
        [ "$count" = 1 ] || { echo "Use a merge commit for multi-commit promotions" >&2; exit 1; }
    fi
    git diff --binary "$merge^1" "$merge" > "$temp/ticket.patch"
fi
git apply --index --3way "$temp/ticket.patch"
git commit -m "Promote PR #$number to $target"
if [ "$early" = 1 ] && [ "$(open_ticket)" != "$pair" ]; then
    echo "Source PR changed. Retry with its latest revision." >&2
    exit 1
fi
if git ls-remote --exit-code origin "refs/heads/$branch" >/dev/null; then
    git fetch --quiet origin "refs/heads/$branch"
    git diff --quiet HEAD FETCH_HEAD || { echo "Existing promotion branch differs" >&2; exit 1; }
else
    status=$?
    [ "$status" = 2 ] || exit "$status"
    git push origin "HEAD:refs/heads/$branch"
fi
gh pr create --repo "$repo" --draft --base "$target" --head "$branch" \
    --title "Promote #$number to $target" --body "Ticket changes from #$number."
