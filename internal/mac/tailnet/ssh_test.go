package tailnet

import (
	"os"
	"path/filepath"
	"slices"
	"testing"
)

func TestOnlyTheKeysFromTailscaleCount(t *testing.T) {
	device := Device{Addresses: []string{"100.64.0.1"}, HostKeys: []string{"ssh-ed25519 AAAA", "ssh-rsa BBBB"}}
	path := filepath.Join(t.TempDir(), "known_hosts")
	if err := device.KnownHosts(path); err != nil {
		t.Fatal(err)
	}
	if text, err := os.ReadFile(path); err != nil || string(text) != "100.64.0.1 ssh-ed25519 AAAA\n100.64.0.1 ssh-rsa BBBB\n" {
		t.Errorf("got %q, %v", text, err)
	}
	arguments := device.SSH(t.Context(), path, "p1-files", "files").Args
	for _, option := range []string{"StrictHostKeyChecking=yes", "UserKnownHostsFile=" + path, "IdentityFile=/dev/null"} {
		if !slices.Contains(arguments, option) {
			t.Errorf("%s is missing in %q", option, arguments)
		}
	}
	// Without -F, the settings of the user could change all of that.
	if !slices.Equal(arguments[:3], []string{"ssh", "-F", "/dev/null"}) ||
		!slices.Equal(arguments[len(arguments)-2:], []string{"p1-files@100.64.0.1", "files"}) {
		t.Errorf("got %q", arguments)
	}
}
