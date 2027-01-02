package tailscale

import (
	"context"
	"fmt"
	"io"
	"strings"
	"time"

	"github.com/dobosmarton/sleipnr/internal/mac/config"
	"github.com/dobosmarton/sleipnr/internal/mac/keychain"
	"github.com/dobosmarton/sleipnr/internal/mac/tailnet"
)

// A token lasts an hour. A new one needs the key, and macOS asks you again.
const useTokenFor = 50 * time.Minute

// Tailnet is the one around a server. It reads the key only once as long as its token works.
type Tailnet struct {
	files    config.Files
	keychain keychain.Keychain
	address  string

	// Nil until the key was needed.
	bought *access
	ends   time.Time
}

// Of is the tailnet of this server. Address is [Host], except in a test.
func Of(files config.Files, keychain keychain.Keychain, address string) *Tailnet {
	return &Tailnet{files: files, keychain: keychain, address: address}
}

// access makes macOS ask you, unless it did so a while ago.
func (t *Tailnet) access(ctx context.Context) (access, error) {
	if t.bought != nil && time.Now().Before(t.ends) {
		return *t.bought, nil
	}
	config, err := t.files.Tailnet()
	if err != nil {
		return access{}, err
	}
	id, isThere, err := t.keychain.Account(ctx, config.Keychain)
	if err != nil {
		return access{}, err
	}
	if !isThere {
		return access{}, fmt.Errorf("the Keychain has no key named %s. See infra/README.md", config.Keychain)
	}
	secret, isThere, err := t.keychain.Read(ctx, config.Keychain, id)
	if err != nil {
		return access{}, err
	}
	if !isThere {
		return access{}, fmt.Errorf("the key named %s is gone from the Keychain", config.Keychain)
	}
	started := time.Now()
	bought, err := buyToken(ctx, t.address, id, secret)
	if err != nil {
		return access{}, err
	}
	t.bought, t.ends = &bought, started.Add(useTokenFor)
	return bought, nil
}

func (t *Tailnet) forgetToken() { t.bought = nil }

// --- For the person ---

// Show writes the rules. It needs no key.
func (t *Tailnet) Show(says io.Writer) error {
	config, err := t.files.Tailnet()
	if err != nil {
		return err
	}
	lines, err := asLines(tailnet.PolicyFor(config))
	if err != nil {
		return err
	}
	return say(says, lines...)
}

// Plan compares the rules with Tailscale, and changes nothing.
func (t *Tailnet) Plan(ctx context.Context, says io.Writer) error {
	_, wanted, err := t.plan(ctx)
	if err != nil {
		return err
	}
	return describe(says, wanted)
}

// Apply makes Tailscale match the rules.
func (t *Tailnet) Apply(ctx context.Context, says io.Writer) error {
	access, wanted, err := t.plan(ctx)
	if err != nil {
		return err
	}
	if err := describe(says, wanted); err != nil || len(wanted.changes) == 0 {
		return err
	}
	if err := access.apply(ctx, wanted); err != nil {
		return err
	}
	return say(says, "Applied. Tailscale matches the code.")
}

func (t *Tailnet) plan(ctx context.Context) (access, plan, error) {
	config, err := t.files.Tailnet()
	if err != nil {
		return access{}, plan{}, err
	}
	access, err := t.access(ctx)
	if err != nil {
		return access, plan{}, err
	}
	wanted, err := access.plan(ctx, tailnet.PolicyFor(config))
	return access, wanted, err
}

func describe(says io.Writer, wanted plan) error {
	if len(wanted.changes) == 0 {
		return say(says, "Tailscale already matches the code.")
	}
	return say(says, wanted.changes...)
}

func say(says io.Writer, lines ...string) error {
	_, err := fmt.Fprintln(says, strings.Join(lines, "\n"))
	return err
}
