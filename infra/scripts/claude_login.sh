#!/bin/bash
# Signs one project in to Claude. You run it yourself in a terminal, as the project's account.
# The setup installs it as sleipnr-claude-login.
#
# The token stays on this server: nothing else reads it, and it is only saved if it works.
set -euo pipefail
umask 077

folder=~/.config/sleipnr

works() {
  # "claude auth status" also accepts a token that does not exist, so this asks a tiny question.
  (cd ~/work && env -u ANTHROPIC_API_KEY CLAUDE_CODE_OAUTH_TOKEN="$1" \
    claude -p 'Reply with OK.' --model haiku --output-format json < /dev/null > /dev/null 2>&1)
}

claude setup-token

printf '\nCopy the token shown above. Then paste it here and press Enter. It stays hidden.\n'
read -rsp 'Token: ' token
# Copying from a narrow window can add spaces.
token=${token//[[:space:]]/}
if [[ ! $token =~ ^sk-ant-[A-Za-z0-9_-]+$ ]]; then
  printf '\nThat is not a Claude token. Nothing was saved.\n' >&2
  exit 1
fi
printf '\nTesting it ...\n'
if ! works "$token"; then
  echo 'Claude did not accept the token. Nothing was saved.' >&2
  exit 1
fi
mkdir -p "$folder"
printf 'export CLAUDE_CODE_OAUTH_TOKEN=%s\n' "$token" > "$folder/claude.env.new"
mv "$folder/claude.env.new" "$folder/claude.env"

# Removes the token from the screen and from what you can scroll back to.
printf '\033[H\033[2J\033[3J'
echo 'Claude is signed in.'
