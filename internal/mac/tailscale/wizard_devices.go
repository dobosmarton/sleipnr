package tailscale

import (
	"context"
	"errors"
)

// waiting is a device that you have to recognize.
type waiting struct {
	ID    string `json:"id"`
	Name  string `json:"name"`
	Since string `json:"since"`
}

func (c *conversation) expectServer(ctx context.Context, asked request) (any, error) {
	return c.expect(ctx, expectedServer(asked.Device))
}

func (c *conversation) expectProject(ctx context.Context, asked request) (any, error) {
	config, err := c.files.Tailnet()
	if err != nil {
		return nil, err
	}
	return c.expect(ctx, expectedProject(asked.Device, config.Login))
}

// expect has those that were waiting already.
func (c *conversation) expect(ctx context.Context, one expected) (any, error) {
	c.approval = nil
	access, err := c.access(ctx)
	if err != nil {
		return nil, err
	}
	if c.approval, err = access.expect(ctx, one); err != nil {
		return nil, err
	}
	earlier := make([]waiting, len(c.approval.earlier))
	for number, one := range c.approval.earlier {
		earlier[number] = waiting{one.ID, one.name(), one.since()}
	}
	return earlier, nil
}

var errNobodyExpected = errors.New("no device is expected, so none was approved")

func (c *conversation) approveEarlier(ctx context.Context, asked request) error {
	if c.approval == nil {
		return errNobodyExpected
	}
	access, err := c.access(ctx)
	if err != nil {
		return err
	}
	return c.approval.approveEarlier(ctx, access, asked.ID)
}

func (c *conversation) approveNewcomer(ctx context.Context, _ request) (any, error) {
	if c.approval == nil {
		return nil, errNobodyExpected
	}
	access, err := c.access(ctx)
	if err != nil {
		return nil, err
	}
	return c.approval.approveNewcomer(ctx, access)
}

func (c *conversation) findDevices(ctx context.Context, asked request) (any, error) {
	access, err := c.access(ctx)
	if err != nil {
		return nil, err
	}
	found, err := access.devicesNamed(ctx, asked.Names)
	names := make([]string, len(found))
	for number, one := range found {
		names[number] = one.name()
	}
	return names, err
}

func (c *conversation) removeDevices(ctx context.Context, asked request) error {
	access, err := c.access(ctx)
	if err != nil {
		return err
	}
	found, err := access.devicesNamed(ctx, asked.Names)
	if err != nil {
		return err
	}
	for _, one := range found {
		if err := access.remove(ctx, one); err != nil {
			return err
		}
	}
	return nil
}
