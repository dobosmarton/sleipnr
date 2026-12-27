#!/bin/bash
# Lists the work that exists only on the server. It runs there, as a project's account, and
# only looks:
#
#   uv run infra/server.py shell private/dev1.json p1 < .agents/skills/sleipnr-setup/scripts/unsaved-work.sh
set -euo pipefail

MOST_FILES=20

count() { wc -l | tr -d ' '; }

echo "Repositories:"
find ~ -path ~/.cache -prune -o -name .git -print 2> /dev/null | while read -r git; do
  repository=$(dirname "$git")
  changed=$(git -C "$repository" status --porcelain | count)
  unpushed=$(git -C "$repository" log --branches HEAD --not --remotes --oneline 2> /dev/null | count)
  stashed=$(git -C "$repository" stash list | count)
  echo "  $repository: $changed changed files, $unpushed commits not pushed, $stashed stashes"
done

echo "Files outside a repository, at most $MOST_FILES:"
find ~ -mindepth 1 \( -path ~/'.*' -o -type d -exec test -e '{}/.git' \; \) -prune \
  -o -type f -print 2> /dev/null | awk -v most="$MOST_FILES" 'NR <= most { print "  " $0 }'

echo "Claude conversations: $(find ~/.claude/projects -name '*.jsonl' 2> /dev/null | count)"
