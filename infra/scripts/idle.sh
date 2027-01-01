#!/bin/bash
# Powers the server off when nobody works on it, so AWS stops charging for it. The setup installs
# it, and it runs every five minutes. Files and conversations stay.
#
# Work means that a terminal had input or output, or that the accounts used the processor. After a
# start that isn't enough: programs come back by themselves, fill the screen and update their files.
# So a start only counts as used once somebody typed something or sent the agent a message.
# Until then the server goes back to sleep early.
set -euo pipefail

root=${1:-} # only for tests: a folder that stands for the whole server
# shellcheck source=/dev/null
. "$root/etc/sleipnr/idle.conf"
state=$root/run/sleipnr-idle

COMING_BACK_MINUTES=2 # programs that come back also read from their terminal
RECENT_MINUTES=6 # since the last check, and a minute more
MICROSECONDS_PER_CPU_PERCENT=10000 # in every second

uptime=$(cut -d. -f1 "$root/proc/uptime")
cpu_time=$(awk '$1 == "usage_usec" { print $2 }' "$root/sys/fs/cgroup/user.slice/cpu.stat")

read_state() {
  if [ -f "$state" ]; then
    read -r last_check last_cpu_time last_busy in_use < "$state"
  else # the first check after a start
    last_check=$uptime last_cpu_time=$cpu_time last_busy=$uptime in_use=no
  fi
}

somebody_is_working() {
  if [ -e "$root/etc/sleipnr/keep-on" ] || [ "$(cpu_percent)" -ge "$CPU_PERCENT" ]; then
    return 0
  fi
  if [ "$in_use" = yes ]; then
    terminal_was_used
  else
    somebody_typed || agent_got_a_message
  fi
}

cpu_percent() {
  local seconds=$((uptime - last_check))
  if [ "$seconds" -le 0 ]; then
    echo 0
  else
    echo $(((cpu_time - last_cpu_time) / (seconds * MICROSECONDS_PER_CPU_PERCENT)))
  fi
}

terminal_was_used() {
  [ -n "$(find "$root/dev/pts" -name '[0-9]*' \
    \( -mmin "-$RECENT_MINUTES" -o -amin "-$RECENT_MINUTES" \) -print -quit)" ]
}

somebody_typed() {
  local minutes=$((uptime / 60 - COMING_BACK_MINUTES))
  [ -n "$(find "$root/dev/pts" -name '[0-9]*' -amin "-$minutes" -print -quit)" ]
}

# This one also works while programs come back. Only real messages have a time.
agent_got_a_message() {
  local started latest
  started=$(($(date +%s) - uptime))
  started=$(date -u -d "@$started" +%FT%T 2> /dev/null || date -u -r "$started" +%FT%T) # Linux, Mac
  latest=$(find "$root"/home/*/.claude/projects -name '*.jsonl' -mmin "-$((uptime / 60 + 1))" \
    -exec grep -h '"type":"user"' {} + 2> /dev/null |
    grep -oE '"timestamp":"[^"]+"' | cut -d'"' -f4 | sort | tail -n 1) || true
  [[ "$latest" > "$started" ]]
}

power_off_after() {
  local minutes=$1 idle_seconds=$2
  if [ "$idle_seconds" -ge $((minutes * 60)) ]; then
    echo "No work for $minutes minutes, powering off."
    systemctl poweroff
  fi
}

read_state
if somebody_is_working; then
  last_busy=$uptime in_use=yes
fi
echo "$uptime $cpu_time $last_busy $in_use" > "$state"

if [ "$in_use" = yes ]; then
  power_off_after "$IDLE_MINUTES" $((uptime - last_busy))
else
  power_off_after "$UNUSED_MINUTES" "$uptime"
fi
