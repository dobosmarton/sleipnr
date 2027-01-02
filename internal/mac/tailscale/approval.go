package tailscale

import (
	"context"
	"errors"
	"fmt"
	"slices"

	"github.com/dobosmarton/sleipnr/internal/mac/tailnet"
)

const machines = "https://login.tailscale.com/admin/machines"

// expected is the one device that may join. A server has a tag and no owner that counts. A project has
// an owner and no tag.
type expected struct {
	name, owner string
	tags        []string
}

func expectedServer(name string) expected {
	return expected{name: name, tags: []string{tailnet.ServerTag}}
}

func expectedProject(name, owner string) expected { return expected{name: name, owner: owner} }

func (e expected) matches(one device) bool {
	return one.name() == e.name && slices.Equal(one.Tags, e.tags) && (e.owner == "" || one.Owner == e.owner)
}

// approval remembers who was there before, and lets in the expected device after that.
type approval struct {
	expected expected
	// The IDs of those who were there before.
	known []string
	// Those of them that could be the expected one, from a run that stopped. Only you can say so.
	earlier []device
}

func (a access) expect(ctx context.Context, one expected) (*approval, error) {
	found, err := a.devices(ctx)
	if err != nil {
		return nil, err
	}
	started := &approval{expected: one}
	for _, device := range found {
		started.known = append(started.known, device.ID)
		if !device.IsApproved && one.matches(device) {
			started.earlier = append(started.earlier, device)
		}
	}
	return started, nil
}

// approveEarlier is for one that you recognized.
func (a *approval) approveEarlier(ctx context.Context, access access, id string) error {
	number := slices.IndexFunc(a.earlier, func(one device) bool { return one.ID == id })
	if number < 0 {
		return errors.New("nobody asked you about this device, so it was not approved")
	}
	return access.approve(ctx, a.earlier[number])
}

// approveNewcomer is false as long as nobody new is there.
func (a *approval) approveNewcomer(ctx context.Context, access access) (bool, error) {
	found, err := access.devices(ctx)
	if err != nil {
		return false, err
	}
	one, isThere, err := a.newcomer(found)
	if err != nil || !isThere {
		return false, err
	}
	return true, access.approve(ctx, one)
}

// newcomer is the one device that may be approved. Any other new one is an error.
func (a *approval) newcomer(found []device) (one device, isThere bool, err error) {
	fresh := slices.DeleteFunc(slices.Clone(found), func(one device) bool {
		return one.IsApproved || slices.Contains(a.known, one.ID)
	})
	for _, other := range fresh {
		if !a.expected.matches(other) {
			return device{}, false, fmt.Errorf("a device called %s asks to join, but %s was expected. "+
				"Nothing was approved. Look at it on %s", other.name(), a.expected.name, machines)
		}
	}
	switch len(fresh) {
	case 0:
		return device{}, false, nil
	case 1:
		return fresh[0], true, nil
	default:
		return device{}, false, fmt.Errorf("two devices are called %s. See %s", a.expected.name, machines)
	}
}
