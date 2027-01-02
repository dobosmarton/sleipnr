package tailnet

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func tailnetWith(state, devices string) string {
	return fmt.Sprintf(`{"BackendState": %q, "Self": {"DNSName": "mac.example.ts.net."}, "Peer": %s, "More": 1}`, state, devices)
}

func dev1(tags, online string) string {
	return tailnetWith("Running", fmt.Sprintf(`{"key": {"DNSName": "dev1.example.ts.net.", "TailscaleIPs": ["100.64.0.1", "fd7a::1"],
		"Online": %s, "Tags": %s, "sshHostKeys": ["ssh-ed25519 AAAA"], "OS": "linux"}}`, online, tags))
}

func TestAServerIsFoundByItsNameAndTag(t *testing.T) {
	device, err := serverIn([]byte(dev1(`["tag:server"]`, "true")), "dev1")
	if err != nil || device.Addresses[0] != "100.64.0.1" || device.HostKeys[0] != "ssh-ed25519 AAAA" {
		t.Errorf("got %v, %v", device, err)
	}
}

func TestWhatOnlyNeedsTimeIsToldApartFromAProblem(t *testing.T) {
	for _, one := range []struct {
		text, reason string
		isProblem    bool
	}{
		{dev1(`["tag:server"]`, "false"), "paused or offline", false},
		{tailnetWith("Running", `{}`), "not on the tailnet", false},
		{tailnetWith("Running", `null`), "not on the tailnet", false},
		{tailnetWith("Stopped", `{}`), "not connected", false},
		{tailnetWith("Running", `{"key": {"DNSName": "dev10.example.ts.net."}}`), "not on the tailnet", false},
		// Somebody else could have given a device this name.
		{dev1(`["tag:other"]`, "true"), "does not have the tag", true},
		{dev1(`[]`, "false"), "does not have the tag", true},
		{`https://login.tailscale.com/a/secret`, "an answer", true},
	} {
		_, err := serverIn([]byte(one.text), "dev1")
		if err == nil || !strings.Contains(err.Error(), one.reason) || errors.Is(err, ErrNotAwake) == one.isProblem {
			t.Errorf("%s\ngot %v", one.text, err)
		}
		if strings.Contains(err.Error(), "secret") {
			t.Errorf("a sign-in link is in the message: %v", err)
		}
	}
}

// useTailscale puts this script in the place of the real one.
func useTailscale(t *testing.T, script string) {
	t.Helper()
	folder := t.TempDir()
	if err := os.WriteFile(filepath.Join(folder, "tailscale"), []byte("#!/bin/sh\n"+script), 0o700); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", folder+":/usr/bin:/bin")
}

func TestItAsksTailscaleOnThisMac(t *testing.T) {
	useTailscale(t, `[ "$*" = "status --json" ] && echo '`+dev1(`["tag:server"]`, "true")+`'`)
	if device, err := FindServer(t.Context(), "dev1"); err != nil || !device.IsOnline {
		t.Errorf("got %v, %v", device, err)
	}
	useTailscale(t, "exit 1")
	if _, err := FindServer(t.Context(), "dev1"); !errors.Is(err, ErrNotAwake) {
		t.Errorf("got %v", err)
	}
}

// Waiting doesn't help then, so a program in the background must say it.
func TestAMissingTailscaleIsAProblem(t *testing.T) {
	t.Setenv("PATH", t.TempDir())
	if _, err := FindServer(t.Context(), "dev1"); err == nil || errors.Is(err, ErrNotAwake) {
		t.Errorf("got %v", err)
	}
}

// What the script started has its output open, and goes on after the script was stopped.
func TestATailscaleThatHangsKeepsNobodyWaiting(t *testing.T) {
	started := filepath.Join(t.TempDir(), "started")
	useTailscale(t, "touch '"+started+"'\nsleep 20\necho")
	ctx, stop := context.WithCancel(t.Context())
	go func() {
		for _, err := os.Stat(started); err != nil; _, err = os.Stat(started) {
			time.Sleep(10 * time.Millisecond)
		}
		stop()
	}()
	if _, err := FindServer(ctx, "dev1"); !errors.Is(err, ErrNotAwake) {
		t.Errorf("got %v", err)
	}
	if details, err := os.Stat(started); err != nil || time.Since(details.ModTime()) > 10*time.Second {
		t.Errorf("it waited too long, %v", err)
	}
}
