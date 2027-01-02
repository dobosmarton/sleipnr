package tailnet

import (
	"context"
	"os"
	"os/exec"
	"strings"
)

// KnownHosts writes the keys of the device into this file. They come from Tailscale, so nobody else
// can pretend to be the server.
func (d Device) KnownHosts(path string) error {
	var lines strings.Builder
	for _, key := range d.HostKeys {
		lines.WriteString(d.Addresses[0] + " " + key + "\n")
	}
	return os.WriteFile(path, []byte(lines.String()), 0o600)
}

// SSH runs a command there. Tailscale checks who connects. It ends with the context.
func (d Device) SSH(ctx context.Context, knownHosts, account, command string) *exec.Cmd {
	arguments := []string{"-F", "/dev/null"}
	for _, option := range []string{
		"UserKnownHostsFile=" + knownHosts,
		"StrictHostKeyChecking=yes",
		"ConnectTimeout=10",
		// Notice within a minute that the server went to sleep.
		"ServerAliveInterval=15",
		"ServerAliveCountMax=3",
		"IdentitiesOnly=yes",
		"IdentityFile=/dev/null",
	} {
		arguments = append(arguments, "-o", option)
	}
	arguments = append(arguments, account+"@"+d.Addresses[0], command)
	return exec.CommandContext(ctx, "ssh", arguments...)
}
