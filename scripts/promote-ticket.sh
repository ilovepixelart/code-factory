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
case "$origin" in
    http://*@*|https://*@*|http://*'?'*|https://*'?'*)
        echo "Use a credential-free origin URL and a Git credential helper." >&2
        exit 1;;
esac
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
else
    state=$(gh pr view "$number" --repo "$repo" --json state --jq .state)
    [ "$state" = MERGED ] || { echo "Ticket PR must be merged" >&2; exit 1; }
    branch="promotion/$target/pr-$number"
fi
temp=$(mktemp -d)
temp=$(CDPATH='' cd "$temp" && pwd -P)
trap 'rm -rf "$temp"' EXIT
git clone --quiet --single-branch --branch "$target" -- "$origin" "$temp/repo"
cd "$temp/repo"
if [ "$early" = 1 ]; then
    git fetch --quiet origin "$base" "$head"
    # A retargeted PR can have a different delta without changing its head.
    common=$(git merge-base --all "$base" "$head")
    [ "${#common}" = 40 ] || { echo "Expected a single merge base" >&2; exit 1; }
    branch="preview/$target/pr-$number-$common-$head"
    git diff --binary "$common" "$head" > "$temp/ticket.patch"
else
    existing=$(gh pr list --repo "$repo" --head "$branch" --base "$target" --state all --json url --jq '.[0].url // empty')
    if [ -n "$existing" ]; then echo "$existing"; exit 0; fi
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
git switch --create "$branch"
git apply --index --3way "$temp/ticket.patch"
git commit -m "Promote PR #$number to $target"
remote=""
if git ls-remote --exit-code origin "refs/heads/$branch" >/dev/null; then
    git fetch --quiet origin "refs/heads/$branch"
    # A matching final tree can still conceal unrelated commits in its ancestry.
    remote=$(git rev-parse FETCH_HEAD)
    [ "$(git rev-parse 'HEAD^{tree}')" = "$(git rev-parse 'FETCH_HEAD^{tree}')" ] &&
        [ "$(git rev-parse HEAD^)" = "$(git log -1 --format=%P FETCH_HEAD)" ] ||
        { echo "Existing promotion branch differs" >&2; exit 1; }
else
    status=$?
    [ "$status" = 2 ] || exit "$status"
fi
if [ "$early" = 1 ]; then
    existing=$(gh pr list --repo "$repo" --head "$branch" --base "$target" --state all \
        --json state,isCrossRepository,isDraft,headRefOid,url \
        --jq '.[] | "\(.state) \(.isCrossRepository) \(.isDraft) \(.headRefOid) \(.url)"')
    if [ "$(open_ticket)" != "$pair" ]; then
        echo "Source PR changed. Retry with its latest revision." >&2
        exit 1
    fi
    if [ -n "$remote" ]; then
        current=$(git ls-remote --exit-code origin "refs/heads/$branch")
        [ "$current" = "$(printf '%s\trefs/heads/%s' "$remote" "$branch")" ] ||
            { echo "Preview branch changed. Inspect it before retrying." >&2; exit 1; }
    fi
    if [ -n "$existing" ]; then
        url=${existing##* }
        [ -n "$remote" ] && [ "$existing" = "OPEN false true $remote $url" ] ||
            { echo "Review the previous preview before retrying" >&2; exit 1; }
        printf '%s\n' "$url"
        exit 0
    fi
fi
if [ -z "$remote" ]; then
    git push origin "HEAD:refs/heads/$branch"
fi
gh pr create --repo "$repo" --draft --base "$target" --head "$branch" \
    --title "Promote #$number to $target" --body "Ticket changes from #$number."
