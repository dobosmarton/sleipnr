#!/bin/sh
# Stands in for Apple's security command, with one item. It keeps the secret as it arrives, in hex.
cd "$(dirname "$0")" || exit 1
echo "$*" >> words
case "$1" in
find-generic-password)
  [ ! -e locked ] || exit 36
  [ -e account ] || exit 44
  case "$*" in
  *" -w") [ ! -e refuses ] || exit 128; cat secret ;;
  *) echo "    \"acct\"<blob>=\"$(cat account)\"" ;;
  esac
  ;;
delete-generic-password)
  [ -e account ] || exit 44
  rm account secret
  ;;
-i)
  read -r line
  [ ! -e full ] || exit 0
  # shellcheck disable=SC2086 # its words are divided by spaces
  set -- $line
  echo "$6" > account
  echo "${10}" > secret
  echo "$7 $8" > guard
  ;;
esac
