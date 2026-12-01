#!/usr/bin/env bash
# Update castingweekly.com (GitHub Pages, served from main) with what this branch has just built.
#
#   bash pipeline/push_main.sh ["extra commit message line" ...]
#
# main and this branch have separate histories, so this does not merge. It copies every file tracked on this branch
# onto main and removes from main the files this branch no longer has, then copies the built site (site/) to the root
# of main so it is served at castingweekly.com/ (_config.yml keeps site/ itself unpublished). Files that only main has
# (proto.html, CNAME) are left exactly as they are, and the script stops if either would change.
# Never force-pushes.
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"
SRC=$(git rev-parse HEAD)
SHORT=$(git rev-parse --short HEAD)
KEEP=(proto.html CNAME)
SITE_ONLY=(artifact.html template.html)   # in site/ but not published at the root
WT=$(mktemp -d "${TMPDIR:-/tmp}/cw-main.XXXXXX")
trap 'git worktree remove --force "$WT" >/dev/null 2>&1 || true; rm -rf "$WT"' EXIT

attempt() {
  # (set -e is off inside a function called from "if", so each step checks for itself)
  git fetch -q origin main || return 1
  git worktree remove --force "$WT" >/dev/null 2>&1 || true
  rm -rf "$WT"
  git worktree add -q --detach "$WT" origin/main || return 1
  git -C "$WT" checkout "$SRC" -- . || { echo "could not copy the branch onto main" >&2; exit 1; }
  # files the branch has dropped (a page for a removed person or production, ads.txt) must go from main too,
  # or castingweekly.com keeps serving them; the files only main has are left alone
  local dropped
  dropped=$(comm -23 <(git ls-tree -r --name-only origin/main | sort) <(git ls-tree -r --name-only "$SRC" | sort) \
    | grep -vxF -e proto.html -e CNAME || true)
  if [ -n "$dropped" ]; then
    printf '%s\n' "$dropped" | while IFS= read -r f; do git -C "$WT" rm -q -- "$f" || exit 1; done \
      || { echo "could not remove dropped files from main" >&2; exit 1; }
  fi
  # the site lives at the root of castingweekly.com: copy site/ there (pages, assets, sitemap.xml, 404.html)
  ( cd "$WT/site" && tar --exclude="${SITE_ONLY[0]}" --exclude="${SITE_ONLY[1]}" -cf - . ) | tar -C "$WT" -xf - \
    || { echo "could not copy site/ to the root of main" >&2; exit 1; }
  git -C "$WT" add -A || { echo "could not stage the site on main" >&2; exit 1; }
  if ! git -C "$WT" diff --cached --quiet origin/main -- "${KEEP[@]}"; then
    echo "stopped: copying the branch would change ${KEEP[*]} on main" >&2
    exit 1
  fi
  if git -C "$WT" diff --cached --quiet origin/main; then
    echo "main already up to date"
    exit 0
  fi
  msg=(-m "Update castingweekly.com from $SHORT")
  for line in "$@"; do msg+=(-m "$line"); done
  git -C "$WT" commit -q "${msg[@]}" || { echo "commit on main failed" >&2; exit 1; }
  git -C "$WT" push -q origin HEAD:main
}

if ! attempt "$@"; then
  echo "push to main rejected; fetching main again and retrying once" >&2
  attempt "$@"
fi
echo "main is now $(git -C "$WT" rev-parse --short HEAD)"
