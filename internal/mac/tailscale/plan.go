package tailscale

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"slices"
	"strings"

	"github.com/dobosmarton/sleipnr/internal/mac/tailnet"
)

// plan is what would change, and for which version of the rules.
type plan struct {
	policy  tailnet.Policy
	changes []string
	version string
}

func wantedSettings() settings { return settings{NeedsApproval: new(true)} }

// plan compares without changing anything. Tailscale also tests the new rules here.
func (a access) plan(ctx context.Context, policy tailnet.Policy) (plan, error) {
	now, err := a.read(ctx)
	if err != nil {
		return plan{}, err
	}
	if err := a.test(ctx, policy); err != nil {
		return plan{}, err
	}
	rules, err := differences(now.policy, policy)
	if err != nil {
		return plan{}, err
	}
	others, err := differences(now.settings, wantedSettings())
	return plan{policy, slices.Concat(rules, others), now.version}, err
}

// test lets Tailscale run the tests in the rules. Only an empty answer means that they passed.
func (a access) test(ctx context.Context, policy tailnet.Policy) error {
	said, err := a.call(ctx, http.MethodPost, rulesOf+"/validate", policy)
	if err != nil {
		return err
	}
	if text := strings.TrimSpace(string(said.text)); text != "" && text != "{}" && text != "null" {
		return fmt.Errorf("tailscale's check of the new rules failed:\n%s", text)
	}
	return nil
}

// apply writes the changes, and reads everything back to see that they arrived.
func (a access) apply(ctx context.Context, wanted plan) error {
	if wanted.version == "" {
		return errors.New("tailscale sent no version for its rules, so nothing was changed")
	}
	// Approval first: if the second call fails, the tailnet is stricter and not more open.
	if _, err := a.call(ctx, http.MethodPatch, settingsOf, wantedSettings()); err != nil {
		return err
	}
	if _, err := a.callFor(ctx, http.MethodPost, rulesOf, wanted.policy, wanted.version); err != nil {
		return err
	}
	left, err := a.plan(ctx, wanted.policy)
	if err == nil && len(left.changes) > 0 {
		err = fmt.Errorf("applied, but Tailscale still differs:\n%s", strings.Join(left.changes, "\n"))
	}
	return err
}

// update applies what is missing, if anything is.
func (a access) update(ctx context.Context, policy tailnet.Policy) error {
	wanted, err := a.plan(ctx, policy)
	if err != nil || len(wanted.changes) == 0 {
		return err
	}
	return a.apply(ctx, wanted)
}
