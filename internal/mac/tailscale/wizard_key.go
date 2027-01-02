package tailscale

import (
	"context"
	"errors"
	"slices"
)

// hasKey doesn't open it, so macOS doesn't ask you.
func (c *conversation) hasKey(ctx context.Context, _ request) (any, error) {
	config, err := c.files.Tailnet()
	if err != nil {
		return nil, err
	}
	_, isThere, err := c.keychain.Account(ctx, config.Keychain)
	return isThere, err
}

type keyState string

const (
	keyMissing keyState = "missing"
	keyRefused keyState = "refused"
	keyWorks   keyState = "works"
)

type keyReport struct {
	State keyState `json:"state"`
	// Lacks are rights that it needs and doesn't have.
	Lacks []string `json:"lacks"`
}

func (c *conversation) lookAtKey(ctx context.Context, asked request) (any, error) {
	isThere, err := c.hasKey(ctx, asked)
	if err != nil {
		return nil, err
	}
	if isThere == false {
		return keyReport{State: keyMissing}, nil
	}
	access, err := c.access(ctx)
	if errors.Is(err, errKeyRefused) {
		return keyReport{State: keyRefused}, nil
	}
	if err != nil {
		return nil, err
	}
	lacks := slices.DeleteFunc(slices.Clone(rights), func(right string) bool { return slices.Contains(access.rights, right) })
	return keyReport{keyWorks, lacks}, nil
}

func (c *conversation) deleteKey(ctx context.Context, _ request) error {
	config, err := c.files.Tailnet()
	if err != nil {
		return err
	}
	c.forgetToken()
	return c.keychain.DeleteItem(ctx, config.Keychain)
}

// --- Making it, with your access token ---

var errNothingLent = errors.New("there is no access token")

// takeToken only looks at how it is written. Nothing is sent yet.
func (c *conversation) takeToken(_ context.Context, asked request) error {
	if c.lent != nil {
		return errors.New("there is an access token already")
	}
	lent, err := lend(c.address, asked.Token)
	if err != nil {
		return err
	}
	c.lent = lent
	return nil
}

func (c *conversation) hasTag(ctx context.Context, _ request) (any, error) {
	if c.lent == nil {
		return nil, errNothingLent
	}
	return c.lent.hasTag(ctx)
}

func (c *conversation) addTag(ctx context.Context, _ request) error {
	if c.lent == nil {
		return errNothingLent
	}
	config, err := c.files.Tailnet()
	if err != nil {
		return err
	}
	return c.lent.addTag(ctx, config.Login)
}

// older says what happened to the keys of earlier runs.
type older string

const (
	olderNone    older = "none"
	olderDeleted older = "deleted"
	// The new key works, so this is no reason to stop.
	olderStay older = "stay"
)

type madeKey struct {
	Description string `json:"description"`
	Older       older  `json:"older"`
}

func (c *conversation) makeKey(ctx context.Context, _ request) (any, error) {
	if c.lent == nil {
		return nil, errNothingLent
	}
	config, err := c.files.Tailnet()
	if err != nil {
		return nil, err
	}
	server, err := c.files.Server()
	if err != nil {
		return nil, err
	}
	// Ctrl-C in between would leave a key at Tailscale that nobody has.
	ctx, cancel := context.WithTimeout(context.WithoutCancel(ctx), cleanUpWithin)
	defer cancel()
	made := madeKey{"Sleipnr wizard for " + server.Name, olderNone}
	key, err := c.lent.makeKey(ctx, c.keychain, config.Keychain, made.Description)
	if err != nil {
		return nil, err
	}
	c.forgetToken()
	wereThere, err := c.lent.deleteOlder(ctx, key, made.Description)
	switch {
	case err != nil:
		made.Older = olderStay
	case wereThere:
		made.Older = olderDeleted
	}
	return made, nil
}

// giveBack is false if you have to delete the access token yourself.
func (c *conversation) giveBack(ctx context.Context, _ request) (any, error) {
	if c.lent == nil {
		return nil, errNothingLent
	}
	err := c.lent.giveBack(ctx)
	if ctx.Err() == nil {
		c.lent = nil
	}
	return err == nil, nil
}
