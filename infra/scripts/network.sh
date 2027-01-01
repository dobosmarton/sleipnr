#!/bin/bash
# Gives one project a network of its own. Its "localhost" is then a different place from that of
# the server and of every other project, so nobody else can open the sites it runs.
#
# The setup installs this as sleipnr-network, and systemd runs it before the project's services.
# It can run again at any time: it renews the rules and keeps a network that is already there.
#
#   sleipnr-network p1
set -euo pipefail

FIRST_ACCOUNT=1000
AWS_FACTS=169.254.169.254 # tells anyone who asks about the server

project=$1
number=$(($(id -u "$project") - FIRST_ACCOUNT))
link=sleipnr$number
server_end=10.213.$number.1
project_end=10.213.$number.2
internet=$(ip route show default | awk '{ for (i = 1; i < NF; i++) if ($i == "dev" && !n++) print $(i + 1) }')
if [ -z "$internet" ]; then
  echo "The server has no way to the internet yet." >&2
  exit 1
fi

# A cable with one end on the server and the other inside the project's network.
connect() {
  [ -e "/run/netns/$project" ] || ip netns add "$project"
  [ -e "/sys/class/net/$link" ] || ip link add "$link" type veth peer name eth0 netns "$project"
  ip address replace "$server_end/30" dev "$link"
  ip link set "$link" up
  ip -n "$project" address replace "$project_end/30" dev eth0
  ip -n "$project" link set lo up
  ip -n "$project" link set eth0 up
  ip -n "$project" route replace default via "$server_end"
}

# A project may start connections to the internet, and to nothing else: not to the server, not to
# another project, not to the tailnet. Nothing may start a connection to a project. Rex doesn't
# need that, because it opens its own way into the tailnet.
protect() {
  nft -f - << RULES
table inet sleipnr
delete table inet sleipnr
table inet sleipnr {
  chain forward {
    type filter hook forward priority filter; policy accept;
    iifname "sleipnr*" goto from_project
    oifname "sleipnr*" ct state != { established, related } drop
  }
  chain from_project {
    ip daddr $AWS_FACTS reject
    oifname != "$internet" reject
  }
  chain input {
    type filter hook input priority filter; policy accept;
    iifname "sleipnr*" reject
  }
  chain output {
    type filter hook output priority filter; policy accept;
    oifname "sleipnr*" ct state != { established, related } reject
  }
  chain postrouting {
    type nat hook postrouting priority srcnat; policy accept;
    iifname "sleipnr*" masquerade
  }
}
RULES
}

# Only between these two. The server doesn't pass on anything for the tailnet.
pass_on() {
  sysctl -q -w "net.ipv4.conf.$link.forwarding=1" "net.ipv4.conf.$internet.forwarding=1"
}

exec 9< "$0"
flock 9 # at boot this runs for all projects at once, so they take turns
protect # first, so that a project is never connected without the rules
connect
pass_on
