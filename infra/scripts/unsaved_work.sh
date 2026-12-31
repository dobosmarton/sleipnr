#!/bin/bash
# Lists the work that exists only on the server, and prints nothing if there is none. It runs
# there, as a project's account, and only looks:
#
#   uv run infra/server.py shell private/dev1.json p1 < infra/scripts/unsaved_work.sh
set -euo pipefail

MOST_FILES=20

count() { wc -l | tr -d ' '; }

# A project decides what its own Git does, so it could also wait forever.
look() { timeout 20 git -C "$repository" "$@" 2> /dev/null; }

find ~ -path ~/.cache -prune -o -name .git -print 2> /dev/null | while read -r git; do
  repository=$(dirname "$git")
  # A new repository has no commit yet, and Git takes that for an error.
  head=$(look rev-parse --verify --quiet HEAD) || head=
  if changed=$(look status --porcelain | count) &&
    unpushed=$(look rev-list ${head:+HEAD} --branches --not --remotes | count) &&
    stashed=$(look stash list | count); then
    [ "$changed $unpushed $stashed" = "0 0 0" ] ||
      echo "$repository: $changed changed files, $unpushed commits not pushed, $stashed stashes"
  else
    echo "$repository: Git can't read it"
  fi
done || echo "Some folders can't be read, so this list may not be complete"

# A folder with .sleipnr-id is shared as a whole, so the Mac has it too.
is_saved=(-exec test -e '{}/.git' \; -o -exec test -e '{}/.sleipnr-id' \;)
loose=$(find ~ -mindepth 1 \( -path ~/'.*' -o -type d \( "${is_saved[@]}" \) \) -prune \
  -o -type f -print 2> /dev/null || true)
if [ -n "$loose" ]; then
  echo "$(count <<< "$loose") files outside a repository, such as:"
  awk -v most="$MOST_FILES" 'NR <= most { print "  " $0 }' <<< "$loose"
fi

conversations=$(find ~/.claude/projects -name '*.jsonl' 2> /dev/null | count || true)
[ "$conversations" = 0 ] || echo "$conversations conversations with Claude"
