package tailscale

import (
	"context"
	"errors"
	"slices"

	"github.com/dobosmarton/sleipnr/internal/mac/config"
	"github.com/dobosmarton/sleipnr/internal/mac/tailnet"
)

func (c *conversation) areNamesOn(ctx context.Context, _ request) (any, error) {
	access, err := c.access(ctx)
	if err != nil {
		return nil, err
	}
	return access.namesAreOn(ctx)
}

func (c *conversation) turnOnNames(ctx context.Context, _ request) error {
	access, err := c.access(ctx)
	if err != nil {
		return err
	}
	return access.turnOnNames(ctx)
}

func (c *conversation) showPlan(ctx context.Context, _ request) (any, error) {
	c.shown = nil
	_, wanted, err := c.plan(ctx)
	if err != nil {
		return nil, err
	}
	c.shown = &wanted
	return wanted.changes, nil
}

// applyShown applies exactly what you saw. If the rules changed since then, Tailscale refuses it.
func (c *conversation) applyShown(ctx context.Context, _ request) error {
	if c.shown == nil {
		return errors.New("no plan was shown, so nothing was applied")
	}
	access, err := c.access(ctx)
	if err != nil {
		return err
	}
	wanted := *c.shown
	c.shown = nil
	return access.apply(ctx, wanted)
}

// update is for a change that you agreed to already, such as the address of a new project.
func (c *conversation) update(ctx context.Context, _ request) error {
	return c.replaceRules(ctx, tailnet.PolicyFor)
}

func (c *conversation) close(ctx context.Context, _ request) error {
	return c.replaceRules(ctx, tailnet.ClosedPolicy)
}

func (c *conversation) replaceRules(ctx context.Context, policyFor func(config.Tailnet) tailnet.Policy) error {
	config, err := c.files.Tailnet()
	if err != nil {
		return err
	}
	access, err := c.access(ctx)
	if err != nil {
		return err
	}
	return access.update(ctx, policyFor(config))
}

// trust changes the rules, so that only the file accounts of these projects need no confirmation.
func (c *conversation) trust(ctx context.Context, asked request) error {
	config, err := c.files.Tailnet()
	if err != nil || slices.Equal(config.TestedFileAccounts, asked.Projects) {
		return err
	}
	config.TestedFileAccounts = asked.Projects
	access, err := c.access(ctx)
	if err != nil {
		return err
	}
	if err := access.update(ctx, tailnet.PolicyFor(config)); err != nil {
		return err
	}
	return c.files.SaveTailnet(config)
}
