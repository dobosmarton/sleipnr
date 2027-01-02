// Package tailnet finds a server among the devices of the tailnet, and connects to it. It also has the
// rules for which device may reach what.
package tailnet

import (
	"context"
	"encoding/json/v2"
	"errors"
	"fmt"
	"os/exec"
	"slices"
	"strings"
	"time"
)

// ServerTag is what the access rules know a server by.
const ServerTag = "tag:server"

const answerWithin = 30 * time.Second

// ErrNotAwake is for a server that this Mac can't reach now, and maybe later. It sleeps, or
// Tailscale is off.
var ErrNotAwake = errors.New("it can't be reached now")

// Device is one on the tailnet, as Tailscale on this Mac knows it.
type Device struct {
	DNSName   string   `json:"DNSName"`
	Addresses []string `json:"TailscaleIPs"`
	IsOnline  bool     `json:"Online"`
	Tags      []string `json:"Tags"`
	HostKeys  []string `json:"sshHostKeys"`
}

type status struct {
	State  string            `json:"BackendState"`
	Others map[string]Device `json:"Peer"`
}

// FindServer asks Tailscale on this Mac. It has [ErrNotAwake] if there is nothing to do but wait.
func FindServer(ctx context.Context, name string) (Device, error) {
	ctx, cancel := context.WithTimeout(ctx, answerWithin)
	defer cancel()
	tailscale := exec.CommandContext(ctx, "tailscale", "status", "--json")
	// On a Mac, it can be a script that starts the real one, which would go on without it.
	tailscale.WaitDelay = time.Second
	text, err := tailscale.Output()
	if errors.Is(err, exec.ErrNotFound) {
		return Device{}, errors.New("there is no program called tailscale on this Mac")
	}
	if err != nil {
		return Device{}, fmt.Errorf("tailscale is not running on this Mac: %w", ErrNotAwake)
	}
	return serverIn(text, name)
}

func serverIn(text []byte, name string) (Device, error) {
	var tailnet status
	if err := json.Unmarshal(text, &tailnet); err != nil {
		// What it says can hold a sign-in link, so it must not reach the message.
		return Device{}, errors.New("tailscale gave an answer that this program doesn't know")
	}
	if tailnet.State != "Running" {
		return Device{}, fmt.Errorf("tailscale is not connected on this Mac: %w", ErrNotAwake)
	}
	for _, device := range tailnet.Others {
		if first, _, _ := strings.Cut(device.DNSName, "."); first == name {
			return device, device.check(name)
		}
	}
	return Device{}, fmt.Errorf("%s is not on the tailnet: %w", name, ErrNotAwake)
}

// check is about the tag first, because the access rules apply to the tag.
func (d Device) check(name string) error {
	switch {
	case !slices.Contains(d.Tags, ServerTag):
		return fmt.Errorf("%s does not have the tag %s, so do not use it", name, ServerTag)
	case !d.IsOnline || len(d.Addresses) == 0:
		return fmt.Errorf("%s is paused or offline: %w", name, ErrNotAwake)
	}
	return nil
}
