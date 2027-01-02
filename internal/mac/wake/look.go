package wake

import (
	"context"
	"errors"

	"github.com/dobosmarton/sleipnr/internal/mac/background"
	"github.com/dobosmarton/sleipnr/internal/mac/stacks"
)

// Missing is the first thing that waking still needs. The wizard has words for each of them in
// infra/steps/waking.py.
type Missing string

// In this order, apart from Nothing. The last three are about the iPhone.
const (
	Nothing Missing = "nothing"
	// Function is missing if AWS has none, or if this Mac doesn't know how to call it.
	Function       Missing = "function"
	NewestFunction Missing = "newest function"
	// Watcher is the program in the background.
	Watcher     Missing = "watcher"
	PhoneEntry  Missing = "phone entry"
	TheShortcut Missing = "shortcut"
	// Call is one from the iPhone.
	Call Missing = "call"
)

// The function in AWS writes this into its log, with what it then did.
const phoneCalled = "iPhone called."

// MissingOnMac is about opening Rex on this Mac.
func (w Waker) MissingOnMac(ctx context.Context) (Missing, error) {
	access, _, err := w.findAccess(ctx)
	if err != nil || !access.canCall() {
		return Function, err
	}
	template, err := w.template(ctx, access.Secret)
	if err != nil {
		return "", err
	}
	isNewest, err := w.aws.Matches(ctx, template)
	if err != nil || !isNewest {
		return NewestFunction, err
	}
	state, err := w.mac.Programs.Look(ctx, w.watcher())
	if err != nil || state != background.Running {
		return Watcher, err
	}
	return Nothing, nil
}

// MissingOnPhone is about what iCloud brings to the iPhone.
func (w Waker) MissingOnPhone(ctx context.Context) (Missing, error) {
	access, _, err := w.findAccess(ctx)
	if err != nil || !access.canCall() {
		return Function, err
	}
	isListed, err := w.mac.PhoneList.holds(w.server.Name, access)
	if err != nil || !isListed {
		return PhoneEntry, err
	}
	hasShortcut, err := w.mac.Shortcuts.has(ctx)
	if err != nil || !hasShortcut {
		return TheShortcut, err
	}
	return Nothing, nil
}

func (w Waker) logGroup() string { return "/sleipnr/" + w.stack() }

// MissingCall is about the automation on the iPhone. AWS keeps what the function says for 30 days.
func (w Waker) MissingCall(ctx context.Context) (Missing, error) {
	access, _, err := w.findAccess(ctx)
	if err != nil || !access.canCall() {
		return Function, err
	}
	type log struct {
		Events []any `json:"events"`
	}
	found, err := stacks.Read[log](w.aws.Ask(
		ctx, "logs", "filter-log-events", "--log-group-name", w.logGroup(), "--filter-pattern", `"`+phoneCalled+`"`,
	))
	if err != nil || len(found.Events) == 0 {
		return Call, err
	}
	return Nothing, nil
}

// Remains is whether there is anything for Remove.
func (w Waker) Remains(ctx context.Context) (bool, error) {
	state, problemOfMac := w.mac.Programs.Look(ctx, w.watcher())
	isListed, problemOfList := w.mac.PhoneList.has(w.server.Name)
	_, hasSecret, problemOfKeychain := w.findAccess(ctx)
	hasFunction, problemOfAWS := w.aws.Has(ctx, w.stack())
	return state != background.Absent || isListed || hasSecret || hasFunction,
		errors.Join(problemOfMac, problemOfList, problemOfKeychain, problemOfAWS)
}

// Remove takes everything away that could wake the server. The secret goes last: if AWS fails, Remains
// still says that there is something left.
func (w Waker) Remove(ctx context.Context) error {
	if err := w.Unwatch(ctx); err != nil {
		return err
	}
	if err := w.mac.PhoneList.remove(w.server.Name); err != nil {
		return err
	}
	hasFunction, err := w.aws.Has(ctx, w.stack())
	if err != nil {
		return err
	}
	if hasFunction {
		if err := w.aws.Delete(ctx, w.stack()); err != nil {
			return err
		}
	}
	if err := w.mac.Keychain.Delete(ctx, item, w.server.Name); err != nil {
		return err
	}
	return w.say("The function in AWS is gone too, with its secret.")
}
